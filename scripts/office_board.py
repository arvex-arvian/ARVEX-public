"""Office board: keeps the "ARVEX office" GitHub Project in sync with the tickets.

Run by .github/workflows/office-manager.yml after the manager. Every ticket is on it
(open ones, and ones closed in the last week) with its Stage (Ideas, Backlog, In
progress, In review, Blocked, Done), Developer ("dev: <name>" label), Type, Size, Epic,
Area and ETA, read from its labels and body; the phase is GitHub's own Milestone field.
Creates the project and its fields if they are missing. Needs a classic token with the project scope in GH_TOKEN (the
OFFICE_PROJECT_TOKEN secret): GitHub's own workflow token can't write to a user's
projects. No AI involved.

    python scripts/office_board.py            # sync the board
    python scripts/office_board.py --dry-run  # print the changes only
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # noqa: F401  (tests patch office_board.subprocess.run)
import sys
from datetime import datetime, timedelta, timezone

# isort: off
try:  # re-exported: the rules moved to office_board_rules.py and the gh calls to office_board_gh.py in #1773
    from scripts.office_board_gh import GraphQLError, gh_json, graphql
    from scripts.office_board_rules import (  # noqa: F401
        _AREA, _EPIC, _ETA, _SIZE, AREA, DEVELOPER, DONE_DAYS, EPIC, ETA, SIZE, SIZES, STAGE, STAGES, TEXT_FIELDS, TYPE,
        TYPES, board_changes, details_of, on_board, stage_of)
    from scripts.office_manager import DEVELOPERS, IN_PROGRESS, IN_REVIEW, QUEUE, developer_of  # noqa: F401
except ImportError:  # run as a script: scripts/ is on the path
    from office_board_gh import GraphQLError, gh_json, graphql
    from office_board_rules import (  # noqa: F401
        _AREA, _EPIC, _ETA, _SIZE, AREA, DEVELOPER, DONE_DAYS, EPIC, ETA, SIZE, SIZES, STAGE, STAGES, TEXT_FIELDS, TYPE,
        TYPES, board_changes, details_of, on_board, stage_of)
    from office_manager import DEVELOPERS, IN_PROGRESS, IN_REVIEW, QUEUE, developer_of  # noqa: F401
# isort: on


FIELDS = """fields(first: 50) { nodes { ... on ProjectV2SingleSelectField { id name options { id name } }
    ... on ProjectV2Field { id name } } }"""


def find_project(owner: str, title: str, repo: str, create: bool = True) -> dict | None:
    """The owner's project with this title, created (and linked to the repo) if missing;
    None when it is missing and create is off (a dry run)."""
    data = graphql(f"""query($owner: String!) {{ user(login: $owner) {{ id
        projectsV2(first: 100) {{ nodes {{ id number title url {FIELDS} }} }} }} }}""", owner=owner)
    for project in data["user"]["projectsV2"]["nodes"]:
        if project and project["title"] == title:
            return project
    if not create:
        print(f"Would create the project {title!r}.")
        return None
    print(f"Creating the project {title!r}.")
    name = repo.split("/")[1]
    repo_id = graphql("""query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { id } }""",
                      owner=owner, name=name)["repository"]["id"]
    project = graphql(f"""mutation($ownerId: ID!, $title: String!, $repositoryId: ID!) {{
        createProjectV2(input: {{ownerId: $ownerId, title: $title, repositoryId: $repositoryId}}) {{
          projectV2 {{ id number title url {FIELDS} }} }} }}""",
                      ownerId=data["user"]["id"], title=title, repositoryId=repo_id)
    return project["createProjectV2"]["projectV2"]


def ensure_field(project: dict, name: str, options: dict[str, tuple[str, str]] | None,
                 create: bool = True) -> dict | None:
    """The field with this name, created if missing: single-select with these options, or
    text when options is None. None when it is missing and create is off (a dry run)."""
    for field in project["fields"]["nodes"]:
        if field and field.get("name") == name:
            return field
    if not create:
        print(f"Would create the {name} field.")
        return None
    print(f"Creating the {name} field.")
    if options is None:
        data = graphql("""mutation($projectId: ID!, $name: String!) {
            createProjectV2Field(input: {projectId: $projectId, dataType: TEXT, name: $name}) {
              projectV2Field { ... on ProjectV2Field { id name } } } }""", projectId=project["id"], name=name)
        return data["createProjectV2Field"]["projectV2Field"]
    opts = ", ".join(f'{{name: {json.dumps(n)}, color: {color}, description: {json.dumps(desc)}}}'
                     for n, (color, desc) in options.items())
    data = graphql(f"""mutation($projectId: ID!, $name: String!) {{
        createProjectV2Field(input: {{projectId: $projectId, dataType: SINGLE_SELECT, name: $name,
          singleSelectOptions: [{opts}]}}) {{
          projectV2Field {{ ... on ProjectV2SingleSelectField {{ id name options {{ id name }} }} }} }} }}""",
                   projectId=project["id"], name=name)
    return data["createProjectV2Field"]["projectV2Field"]


BOARD_FIELDS = (STAGE, DEVELOPER, TYPE, SIZE, *TEXT_FIELDS)


def read_items(project_id: str, repo: str) -> dict[int, dict]:
    """Issue number -> {"id": item id, "Stage": ..., "Developer": ..., ...} for this repo's issues."""
    items: dict[int, dict] = {}
    cursor = None
    value = "... on ProjectV2ItemFieldSingleSelectValue { name } ... on ProjectV2ItemFieldTextValue { text }"
    values = "\n".join(f'f{i}: fieldValueByName(name: "{name}") {{ {value} }}' for i, name in enumerate(BOARD_FIELDS))
    while True:
        page_args = {"after": cursor} if cursor else {}
        data = graphql(f"""query($id: ID!, $after: String) {{ node(id: $id) {{ ... on ProjectV2 {{
            items(first: 100, after: $after) {{
            pageInfo {{ hasNextPage endCursor }}
            nodes {{ id content {{ ... on Issue {{ number repository {{ nameWithOwner }} }} }}
              {values} }} }} }} }} }}""", id=project_id, **page_args)
        page = data["node"]["items"]
        for node in page["nodes"]:
            content = node.get("content") or {}
            if (content.get("repository") or {}).get("nameWithOwner", "").lower() == repo.lower():
                item = {"id": node["id"]}
                for i, name in enumerate(BOARD_FIELDS):
                    found = node.get(f"f{i}") or {}
                    item[name] = found.get("name") or found.get("text") or ""
                items[content["number"]] = item
        if not page["pageInfo"]["hasNextPage"]:
            return items
        cursor = page["pageInfo"]["endCursor"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the changes, change nothing")
    args = parser.parse_args()

    if not os.environ.get("GH_TOKEN"):
        print("No OFFICE_PROJECT_TOKEN secret, so the project board is skipped. See docs/automation.md, 'Board'.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = repo.split("/")[0]
    title = os.environ.get("OFFICE_PROJECT_TITLE") or "ARVEX office"
    now = datetime.now(timezone.utc)

    fields = "id,number,title,body,state,labels,closedAt"
    issues = gh_json("issue", "list", "-R", repo, "--state", "open", "--limit", "1000", "--json", fields)
    # By close date, so a ticket closed today is found however old it is.
    since = (now - timedelta(days=DONE_DAYS)).strftime("%Y-%m-%d")
    issues += gh_json("issue", "list", "-R", repo, "--state", "closed", "--search", f"closed:>={since}",
                      "--limit", "1000", "--json", fields)
    create = not args.dry_run
    project = find_project(owner, title, repo, create)
    developers = {n: ("PURPLE", "Office developer") for n in DEVELOPERS}
    # In a dry run a missing field is None; nothing reads it, since a dry run stops before the updates.
    specs = {STAGE: STAGES, DEVELOPER: developers, TYPE: TYPES, SIZE: SIZES, **{name: None for name in TEXT_FIELDS}}
    field_by_name, refused = {}, 0
    for name, options in specs.items() if project else ():
        try:
            field_by_name[name] = ensure_field(project, name, options, create)
        except GraphQLError as err:
            # One field GitHub refuses (a reserved name, say) must not stop the rest of the board.
            print(f"Could not create the {name} field, so it is skipped: {err}", file=sys.stderr)
            refused += 1
    items = read_items(project["id"], repo) if project else {}
    changes = board_changes(issues, items, now)
    if project and create:
        changes = [c for c in changes if c[1] in field_by_name]
    print(f"Board {(project or {}).get('url', title)}: {len(items)} tickets on it, {len(changes)} field changes.")
    if args.dry_run:
        for number, name, value in changes:
            print(f"#{number}: {name} -> {value or '(empty)'}")
        return 0

    node_ids = {i["number"]: i["id"] for i in issues}
    failed = 0
    for number, name, value in changes:
        try:
            if number not in items:
                added = graphql("""mutation($projectId: ID!, $contentId: ID!) {
                    addProjectV2ItemById(input: {projectId: $projectId, contentId: $contentId}) { item { id } } }""",
                                projectId=project["id"], contentId=node_ids[number])
                items[number] = {"id": added["addProjectV2ItemById"]["item"]["id"]}
            field = field_by_name[name]
            ids = {o["name"]: o["id"] for o in field.get("options") or []}
            item = items[number]["id"]
            if value and name in TEXT_FIELDS:
                graphql("""mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $text: String!) {
                    updateProjectV2ItemFieldValue(input: {projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
                      value: {text: $text}}) { projectV2Item { id } } }""",
                        projectId=project["id"], itemId=item, fieldId=field["id"], text=value)
            elif not value:
                graphql("""mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!) {
                    clearProjectV2ItemFieldValue(input: {projectId: $projectId, itemId: $itemId, fieldId: $fieldId}) {
                      projectV2Item { id } } }""", projectId=project["id"], itemId=item, fieldId=field["id"])
            elif value in ids:
                graphql("""mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
                    updateProjectV2ItemFieldValue(input: {projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
                      value: {singleSelectOptionId: $optionId}}) { projectV2Item { id } } }""",
                        projectId=project["id"], itemId=item, fieldId=field["id"], optionId=ids[value])
            else:
                print(f"#{number}: the {name} field has no option {value!r}; add it on the board.", file=sys.stderr)
        except GraphQLError as err:
            failed += 1
            print(f"Could not update #{number} ({name}): {err}", file=sys.stderr)
    return 1 if failed or refused else 0


if __name__ == "__main__":
    sys.exit(main())
