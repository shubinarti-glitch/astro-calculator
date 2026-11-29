"""Publish due Instagram posts and record each attempt in a Git state branch."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys
import time
from urllib import error, parse, request

BASE = "https://graph.instagram.com/v24.0/"
RAW = "https://raw.githubusercontent.com/shubinarti-glitch/astro-calculator/"
QUEUE = Path(__file__).with_name("instagram_queue.json")
STATE = Path("instagram-state/scripts/instagram_state.json")


def api(path, token, fields=None):
    req = request.Request(
        BASE + path,
        data=parse.urlencode(fields).encode() if fields is not None else None,
        headers={"Authorization": "Bearer " + token},
    )
    try:
        with request.urlopen(req, timeout=30) as response:
            return json.load(response)
    except error.HTTPError as exc:
        try:
            details = json.load(exc).get("error", {})
        except ValueError:
            details = {}
        raise RuntimeError(f"Instagram HTTP {exc.code}, code {details.get('code')}, subcode {details.get('error_subcode')}") from None
    except (OSError, ValueError):
        raise RuntimeError("Instagram did not return a readable response") from None


def wait_ready(container, token):
    for _ in range(36):
        status = api(f"{container}?fields=status_code", token)["status_code"]
        if status == "FINISHED":
            return
        if status in {"ERROR", "EXPIRED", "PUBLISHED"}:
            raise RuntimeError(f"Instagram container status: {status}")
        time.sleep(5)
    raise RuntimeError("Instagram media processing timed out")


def prepare(post, base, account_id, token):
    caption = ""
    if post["caption"]:
        with request.urlopen(base + post["caption"], timeout=25) as stream:
            caption = stream.read().decode("utf-8-sig").strip()
        if not caption or len(caption) > 2200:
            raise RuntimeError("Caption is empty or exceeds 2200 characters")
    endpoint = account_id + "/media"
    urls = [base + item for item in post["assets"]]
    fields = {"caption": caption} if caption else {}
    if post["kind"] == "carousel":
        children = [
            api(endpoint, token, {"image_url": url, "is_carousel_item": "true"})["id"]
            for url in urls
        ]
        for child in children:
            wait_ready(child, token)
        fields.update(media_type="CAROUSEL", children=",".join(children))
    elif post["kind"] == "reel":
        fields.update(media_type="REELS", video_url=urls[0], share_to_feed="true")
    else:
        fields["image_url"] = urls[0]
    container = api(endpoint, token, fields)["id"]
    wait_ready(container, token)
    return container


def save(state, message):
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for arguments in (
        ("add", "--", "scripts/instagram_state.json"),
        ("-c", "user.name=AstroSMap Publisher", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com", "commit", "-m", message),
        ("push", "origin", "HEAD:refs/heads/instagram-publication-state"),
    ):
        subprocess.run(["git", "-C", "instagram-state", *arguments], check=True)


def main():
    data = json.loads(QUEUE.read_text())
    posts = data["posts"]
    if sys.argv[1:] == ["--preview"]:
        print(f"Configured posts: {len(posts)}")
        for post in posts[:8]:
            print(post["at"], post["key"])
        return 0

    now = datetime.now().astimezone()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    due = []
    for post in posts:
        at = datetime.fromisoformat(post["at"])
        if now - timedelta(hours=12) <= at <= now and post["key"] not in state:
            due.append(post)
    if not due:
        print("No posts due.")
        return 0

    token = os.environ["INSTAGRAM_ACCESS_TOKEN"]
    account = api("me?fields=user_id,username", token)
    if account.get("username") != "astrosmap.ru":
        raise SystemExit("Wrong Instagram account.")
    account_id = str(account["user_id"])
    base = RAW + data["media_ref"] + "/"
    failed = False
    for post in due:
        key = post["key"]
        predecessor = post.get("after")
        if predecessor and state.get(predecessor, {}).get("status") != "published":
            print(f"{key}: waiting for {predecessor}.", flush=True)
            failed = True
            continue
        try:
            container = prepare(post, base, account_id, token)
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            print(f"{key}: media preparation failed ({type(exc).__name__}).", flush=True)
            if isinstance(exc, RuntimeError):
                print(str(exc), flush=True)
            failed = True
            continue

        state[key] = {"status": "publishing", "container_id": container}
        save(state, "Record Instagram publication attempt")
        try:
            media = api(account_id + "/media_publish", token, {"creation_id": container})
            media_id = media["id"]
        except (RuntimeError, KeyError) as exc:
            print(f"{key}: publication requires reconciliation ({exc}).", flush=True)
            failed = True
            continue
        state[key].update(status="published", media_id=media_id)
        save(state, "Record published Instagram media")
        print(f"{key}: published media ID {media_id}", flush=True)
        try:
            print(api(f"{media_id}?fields=permalink", token)["permalink"], flush=True)
        except (RuntimeError, KeyError):
            print("Permalink temporarily unavailable.", flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
