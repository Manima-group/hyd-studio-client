"""A notification leads to the record it is about, not just to the project it belongs to."""

import re
from pathlib import Path

import hyd

# Links that rightly stop at a page: being added to a project, a project that has started, and the handover checklist.
PAGES = {"/projects/{pid}", "/projects/{project_id}", "/projects/{pr.id}/handover"}


def test_every_notification_names_its_record():
    links = []
    for path in Path(hyd.__path__[0]).rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        links += [(path.name, m[1]) for m in re.finditer(r'\blink=\s*f?"([^"]+)"', src)]
    assert len(links) > 25
    vague = [x for x in links if x[1] not in PAGES and not re.search(r"\{\w+\.(id|design_version_id)\}$", x[1])]
    assert not vague
