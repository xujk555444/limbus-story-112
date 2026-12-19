"""V2.2 workflow entry point. Only an acknowledged Pages readback can promote a backup."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.error import HTTPError

from build_story import require
from quality_story import review_reasons, summary
from stable_story import Vault, pack
from sync_story import LATEST, SITE, latest, stage, fetch, restore_installer
from verify_story import FILES, LiveMismatch, verify


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def note(message):
    print(message, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            print(message, file=stream)
            print(file=stream)


def show(report, *, new_build=False):
    quality = report["audit"]
    note(f"上游版本 **{report['version']}** · 来源标识 `{report['source']}`")
    note(summary(quality))
    # Keep the original quality report on later readbacks without re-announcing old findings.
    if new_build:
        for warning in quality["warnings"]:
            print("::warning::" + warning)


def describe(vault):
    stable = vault.state["stable"]
    available = sum(vault.available(item["key"]) for item in stable)
    note(f"可用备份 {available}/3 · 最近完整回读 {vault.state['checked'] or '待核验'}（北京时间）")
    for i, item in enumerate(stable, 1):
        if not vault.available(item["key"]):
            note(f"- restore-{i}　备份缺失或损坏，不能使用")
            continue
        note(f"- restore-{i}　{item['version']}　{item['coverage']:.2f}%　`{item['key'][8:20]}`")
    if vault.state.get("held"):
        note("已锁定恢复的版本。手动运行 sync 可恢复跟随上游。")


def read_report(vault, item):
    with tempfile.TemporaryDirectory() as tmp:
        return vault.read(item, Path(tmp))


@contextmanager
def refreshed_backup(vault, item, parent=None):
    """Keep archived modules and rejected candidates out of the Pages tree."""
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        staging = Path(tmp) / "site"
        archived = vault.read(item, staging)
        current = restore_installer(staging, archived)
        yield archived, current, staging


def stage_backup(staging, site):
    require(not site.exists(), "Release directory already exists")
    staging.rename(site)


def promote(vault, attempts):
    vault.promote(today())
    note(f"第 {attempts} 次回读通过。已确认线上文件与备份一致。")
    describe(vault)


def finish(vault):
    pending = vault.state["pending"]
    require(pending, "No pending deployment")
    with refreshed_backup(vault, pending) as (report, refreshed, _):
        require(report["files"] == refreshed["files"], "Pending installer is obsolete")
    show(report)
    try:
        attempts = verify(SITE, report["files"])
    except LiveMismatch:
        stable = vault.state["stable"]
        if (stable and not pending["hold"] and not pending.get("recover")
                and pending["source"] != stable[0]["source"]):
            # Pin the exact pre-deployment backup. Never infer a replacement from a later slot.
            vault.save(pending={**pending, "recover": stable[0]["key"]})
            note("**新资源发布后持续错版或缺失。** 下一轮自动任务先复核候选，"
                 "仍错版时仅恢复本次发布前的稳定资源。")
        raise
    promote(vault, attempts)


def queue(vault, site, report, *, hold=False):
    require(report["files"].keys() == set(FILES), "Expected the C installer and its paired downloads")
    show(report, new_build=True)
    key = vault.upload(pack(site, report))
    item = {"key": key, "version": report["version"], "source": report["source"],
            "index": report["files"]["index.html"]["sha256"],
            "coverage": report["audit"]["coverage"], "hold": hold}
    # Prove the draft can be downloaded and restored before letting Pages change.
    require(read_report(vault, item) == report, "Backup round trip mismatch")
    vault.save(pending=item)
    note("候选包已回读并逐文件校验，等待 Pages 部署及线上核验。")
    return True


def check_quality(report, prior, reviewed_source):
    """Never let an upstream warning override integrity checks or approve a different build."""
    reasons = review_reasons(report["audit"], prior["audit"] if prior else {})
    if not reasons:
        return
    if reviewed_source == report["source"]:
        note(f"已人工复核本次同步的来源 `{reviewed_source}`，继续校验备份和线上文件。")
        return
    show(report, new_build=True)
    note("**已暂停发布，未上传候选包。** 请核对上游变化。等待上游修复即可自动重查。"
         "确认变化符合预期后，可手动选 `sync`，在 `reviewed_source` 填入本次来源标识 "
         f"`{report['source']}`。")
    raise ValueError("需要复核资源质量，" + "，".join(reasons))


def restore(vault, site, slot):
    stable = vault.state["stable"]
    require(1 <= slot <= len(stable), "Selected backup slot is empty")
    record = stable[slot - 1]
    with refreshed_backup(vault, record, site.parent) as (report, refreshed, staging):
        stage_backup(staging, site)
    if refreshed["files"] != report["files"]:
        note(f"恢复第 {slot} 份已验证资源，继续使用当前安装页与模块。线上核验成功后锁定。")
        return queue(vault, site, refreshed, hold=True)
    show(report)
    vault.save(pending={**record, "hold": True})
    note(f"准备恢复第 {slot} 份已验证备份，成功后锁定版本。")
    return True


def recheck_pending(vault, site, mode):
    pending = vault.state["pending"]
    recover = pending.get("recover") if not pending["hold"] else None
    note("上一次发布尚未确认，优先复核同一候选包。")
    with refreshed_backup(vault, pending, site.parent) as (report, refreshed, staging):
        obsolete = refreshed["files"] != report["files"]
        require(not obsolete or mode != "check", "Pending installer is obsolete. Resume on the next schedule.")

        def replace_installer():
            note("沿用待确认的资源，更新已过期的安装页与模块。")
            stage_backup(staging, site)
            return queue(vault, site, refreshed, hold=pending["hold"])

        if obsolete and not recover:
            return replace_installer()
        show(report)
        try:
            attempts = verify(SITE, report["files"], delays=(30, 90, 180) if mode == "check" else ())
        except LiveMismatch:
            if mode == "check":
                raise
            if recover:
                stable = vault.state["stable"]
                require(stable and stable[0]["key"] == recover
                        and stable[0]["source"] != pending["source"], "Recovery baseline changed")
                note(f"::warning::复核仍错版，自动恢复发布前的 {stable[0]['version']}。"
                     "仅在完整回读通过后锁定，请核对故障原因再使用 sync。")
                return restore(vault, site, 1)
            stage_backup(staging, site)
            note("::warning::上次发布仍未通过，重新部署已核验的同一候选包。")
            return True
        except RuntimeError:
            note("无法确认线上文件状态，保留待确认候选，暂不部署或回退。")
            raise
        if obsolete:
            # A late receipt can clear a mismatch, never approve an outdated installer.
            return replace_installer()
        promote(vault, attempts)
        return False


def prepare(vault, site, mode, reviewed_source=""):
    require(not reviewed_source or mode == "sync", "只有手动 sync 可指定已复核来源")
    stable = vault.state["stable"]
    active = stable[0] if stable else None
    pending = vault.state["pending"]
    if mode.startswith("restore-"):
        require(mode in ("restore-1", "restore-2", "restore-3"), "Invalid restore slot")
        return restore(vault, site, int(mode[-1]))

    require(mode in ("schedule", "push", "sync", "check"), "Invalid workflow mode")
    if pending and mode != "sync":
        return recheck_pending(vault, site, mode)

    held = bool(vault.state.get("held")) and mode != "sync"
    release = None
    upstream_error = None
    if mode == "schedule" and not held:
        try:
            release = latest()
        except (OSError, HTTPException) as error:
            if not active or vault.state["checked"] == today():
                raise
            upstream_error = error
            note("::warning::上游连接失败，本次仍将执行独立巡检。")
    # A new deployment gets its own full check. A stale copy of the old site
    # must not prevent a new upstream release from repairing it.
    unchanged = active and release and release[1] == active["source"]
    if mode == "check" or (active and (held or unchanged or (mode == "schedule" and not release))):
        require(active, "No stable backup to verify")
        if mode == "check" or vault.state["checked"] != today():
            # No successful receipt on error, even if a manual check failed earlier today.
            vault.save(checked="")
            report = read_report(vault, active)
            show(report)
            attempts = verify(SITE, report["files"])
            vault.save(checked=today())
            vault.prune()
            note(f"完整巡检通过，回读 {attempts} 次。")
        if mode == "check" or held:
            describe(vault)
            return False

    if upstream_error is not None:
        # fetch() already exhausted the applicable retry budget. Preserve the original failure.
        raise upstream_error
    release = release or latest()
    if reviewed_source and reviewed_source != release[1]:
        note(f"**已停止同步。** 最新资源来源为 `{release[1]}`，与复核标识不同，请重新核对。")
        raise ValueError("资源来源与复核标识不符")
    if active and mode == "schedule" and release[1] == active["source"]:
        index = fetch(SITE + "index.html", 1 << 20)
        require(hashlib.sha256(index).hexdigest() == active["index"], "Unexpected live index")
        note(f"上游 {release[2]} 未变化，跳过构建与部署。")
        describe(vault)
        return False

    if active and mode == "sync" and not vault.available(active["key"]):
        note("::warning::当前备份不可读取，按手动同步请求重新构建，本次无历史对照。")
        prior = None
    else:
        prior = read_report(vault, active) if active else None
    report = stage(site, release, prior["audit"] if prior else None)
    check_quality(report, prior, reviewed_source)
    if prior and prior["files"] == report["files"]:
        # A manual redeploy of identical resources should not rotate out a real backup.
        show(report, new_build=True)
        if mode == "push":
            try:
                verify(SITE, report["files"], delays=())
            except LiveMismatch:
                note("::warning::同版线上文件未通过回读，重新部署已验证的备份。")
            else:
                if vault.state["checked"] != today():
                    vault.save(checked=today())
                note(f"{len(report['files'])} 份文件与线上一致，跳过重复部署。")
                describe(vault)
                return False
        vault.save(pending={**active, "hold": False})
        return True
    return queue(vault, site, report)


def main():
    note("## 剧情大字后台 V2.2")
    try:
        vault = Vault.open()
        if sys.argv[1:] == ["finish"]:
            finish(vault)
            return
        event = os.environ["GITHUB_EVENT_NAME"]
        mode = (os.environ.get("STORY_MODE") or "sync") if event == "workflow_dispatch" else event
        note(f"本次任务为 {mode}。")
        reviewed = os.environ.get("REVIEWED_SOURCE", "").strip() if event == "workflow_dispatch" else ""
        changed = prepare(vault, Path("_site"), mode, reviewed)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"changed={str(changed).lower()}", file=output)
    except Exception as exc:
        if isinstance(exc, HTTPError) and exc.geturl() == LATEST and exc.code in (403, 429):
            note(f"GitHub 暂时限制或拒绝了上游查询（HTTP {exc.code}）。"
                 "本轮未取得新版本信息，未发起部署。下轮定时任务会再查。")
        note(f"**本次任务未通过**，请查看最后一个失败步骤。错误类型为 {type(exc).__name__}。")
        raise


def run():
    # Run once during preparation, even on a no-op schedule. Keep the release
    # token out of the monitor and never make publication depend on its result.
    if sys.argv[1:] == ["finish"]:
        return main()
    try:
        # Windows needs SYSTEMROOT to load its network provider.
        env = {key: os.environ[key] for key in ("GITHUB_STEP_SUMMARY", "SYSTEMROOT") if key in os.environ}
        monitor = subprocess.Popen(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("check_module.py"))],
            env=env,
        )
    except OSError:
        print("::warning::未能启动原作者模块检查。")
        return main()
    try:
        main()
    finally:
        try:
            if monitor.wait(timeout=22):
                print("::warning::原作者模块检查异常退出，未能核实规则。")
        except subprocess.TimeoutExpired:
            monitor.kill()
            monitor.wait()
            print("::warning::原作者模块检查超时，未能核实规则。")


if __name__ == "__main__":
    run()
