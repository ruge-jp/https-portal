"""公開したイメージのタグ更新を Compose リポジトリに提案する。"""

import base64
import json
import re
import subprocess
import sys
import time

REPO = "ruge-jp/alvaldi-compose"
BASE = "main"
FILE = "https-portal/compose.yaml"
TAG_PATTERN = r"v([0-9]+)\.([0-9]+)\.([0-9]+)(?:-([1-9][0-9]*))?"
IMAGE_LINE = re.compile(
    rf"(^    image: ghcr\.io/ruge-jp/https-portal:)({TAG_PATTERN})$",
    re.MULTILINE,
)


def tag_order(tag):
    match = re.fullmatch(TAG_PATTERN, tag)
    if not match:
        raise ValueError(f"Unexpected release tag: {tag}")
    return tuple(int(part or 0) for part in match.groups())


def gh(*args, payload=None):
    return subprocess.run(
        ["gh", *args], input=None if payload is None else json.dumps(payload),
        check=True, text=True, stdout=subprocess.PIPE,
    ).stdout.strip()


def api(path, payload=None, method=None):
    option = ["--method", method] if method is not None else []
    if payload is not None:
        option += ["--input", "-"]
    return json.loads(gh("api", f"repos/{REPO}/{path}", *option, payload=payload))


def compose(ref):
    entry = api(f"contents/{FILE}?ref={ref}")
    return base64.b64decode(entry["content"]).decode(), entry["sha"]


def image_line(text):
    matches = list(IMAGE_LINE.finditer(text))
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one versioned HTTPS-PORTAL image in Compose")
    return matches[0]



def merge(pr):
    fields = "state,mergeStateStatus,headRefOid"
    for _ in range(10):
        status = json.loads(gh("pr", "view", "-R", REPO, str(pr), "--json", fields))
        if status["state"] == "MERGED":
            return
        if status["mergeStateStatus"] != "UNKNOWN":
            break
        time.sleep(1)
    else:
        raise RuntimeError("GitHub did not determine if the Compose pull request can merge")
    args = ("pr", "merge", "-R", REPO, str(pr), "--squash",
            "--match-head-commit", status["headRefOid"])
    if status["mergeStateStatus"] == "CLEAN":
        print(gh(*args))
        return
    try:
        print(gh(*args, "--auto"))
    except subprocess.CalledProcessError:
        latest = json.loads(gh("pr", "view", "-R", REPO, str(pr), "--json", fields))
        if latest["state"] == "MERGED":
            return
        if latest["mergeStateStatus"] == "CLEAN" and latest["headRefOid"] == status["headRefOid"]:
            print(gh(*args))
        else:
            raise


def update(tag):
    desired = tag_order(tag)
    current_text, _ = compose(BASE)
    if desired <= tag_order(image_line(current_text)[2]):
        print(f"Compose already selects {image_line(current_text)[2]} or newer than {tag}")
        return

    branch = f"release/https-portal-{tag}"
    refs = api(f"git/matching-refs/heads/{branch}")
    if not any(ref["ref"] == f"refs/heads/{branch}" for ref in refs):
        base = api(f"git/ref/heads/{BASE}")["object"]["sha"]
        api("git/refs", {"ref": f"refs/heads/{branch}", "sha": base}, "POST")

    text, sha = compose(branch)
    updated = IMAGE_LINE.sub(lambda match: match[1] + tag, text)
    if updated != text:
        api(
            f"contents/{FILE}",
            {"message": f"feat(https-portal): イメージを {tag} に更新する", "branch": branch, "sha": sha,
             "content": base64.b64encode(updated.encode()).decode()},
            "PUT",
        )

    prs = json.loads(gh("pr", "list", "-R", REPO, "--head", branch, "--base", BASE,
                        "--state", "open", "--json", "number"))
    pr = prs[0]["number"] if prs else gh(
        "pr", "create", "-R", REPO, "--base", BASE, "--head", branch,
        "--title", f"feat(https-portal): イメージを {tag} に更新する",
        "--body", f"公開済みの GHCR イメージ {tag} を指定します。",
    )
    merge(pr)


if __name__ == "__main__":
    update(sys.argv[1])
