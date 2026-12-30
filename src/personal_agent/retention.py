"""Explicit retention operations for locally managed artifacts."""

from contextlib import closing

from .config import Config
from .db import Store
from .git import SHA, Git, Workspace
from .github import GitHub
from .models import IDENTIFIER, ControlError
from .voice_clarification import VoiceReceipt
from .worker import worker_lock


def clean_worktree(config: Config, store: Store, job_id: str) -> dict:
    if not IDENTIFIER.fullmatch(job_id):
        raise ControlError("invalid_job", "Expected a valid job ID")
    with worker_lock(config):
        job = store.job(job_id)
        if (job["status"] != "pr_created" or not job["base_branch"] or not job["pr_url"]
                or not SHA.fullmatch(job["head_sha"] or "")):
            raise ControlError("cleanup_not_allowed", "Worktree cleanup requires a published job")
        git = Git.github(job["repository"], config.git_transport)
        workspace = Workspace.for_job(git, config.state_dir, job_id, job["issue_number"], job["base_branch"])
        path = workspace.path
        if job["worktree"] is None:
            return {"job_id": job_id, "removed": False}
        if job["worktree"] != str(path) or job["branch"] != workspace.branch or path.resolve() != path:
            raise ControlError("cleanup_scope_mismatch", "Worktree path or branch differs from the published job")
        removed = path.exists()
        if removed:
            github = GitHub.discover()
            repo = github.repository(job["repository"])
            if github.find_pull_request(repo, workspace.branch, job["head_sha"]) != job["pr_url"]:
                raise ControlError("cleanup_pr_unverified", "Could not verify the published commit from GitHub")
            workspace.verify_clean(job["head_sha"])
            if git.run(path, "status", "--porcelain", "--ignored=matching", "-z"):
                raise ControlError("cleanup_dirty_worktree", "The worktree contains local or ignored files")
            source = path.parent / "source"
            if git.text(path, "rev-parse", "--path-format=absolute", "--git-common-dir") != str(source / ".git"):
                raise ControlError("cleanup_scope_mismatch", "Worktree belongs to a different Git checkout")
            git.run(source, "worktree", "remove", "--", str(path))
        with closing(store.connect()) as db, db:
            db.execute("UPDATE jobs SET worktree = NULL WHERE id = ? AND status = 'pr_created'", (job_id,))
        return {"job_id": job_id, "removed": removed}


def delete_voice_receipt(config: Config, store: Store, identifier: str) -> dict:
    if not IDENTIFIER.fullmatch(identifier):
        raise ControlError("invalid_clarification", "Expected a valid clarification ID")
    question = store.question(identifier)
    path = config.state_dir / "contact-voice" / identifier / "answer.json"
    if path.resolve() != path:
        raise ControlError("cleanup_scope_mismatch", "Receipt path differs from the managed directory")
    if path.exists():
        receipt = VoiceReceipt.load(path)
        if (receipt.clarification_id, receipt.job_id, receipt.session_id) != (identifier, question["job_id"], question["session_id"]):
            raise ControlError("cleanup_scope_mismatch", "Receipt belongs to another worker or clarification")
        path.unlink(missing_ok=True)
    with closing(store.connect()) as db, db:
        db.execute("""UPDATE clarifications SET contact_status = 'voice_receipt_deleted', contact_finished = 1
                      WHERE id = ? AND contact_status = 'voice_confirmation_pending'""", (identifier,))
    return {"clarification_id": identifier, "receipt_deleted": not path.exists()}
