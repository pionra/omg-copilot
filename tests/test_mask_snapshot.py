import json
import importlib.util
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "mask_snapshot.py"
SNAPSHOT = ROOT / "fixtures" / "calendar_snapshot_2026-11-21.json"
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+\-/])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?![A-Za-z0-9.-])")
PHONE_RE = re.compile(r"(?<!\d)(?:0\d{1,2}[- .)]?\d{3,4}[- .]?\d{4})(?!\d)")


def run_mask(input_path: Path, output_path: Path) -> None:
    subprocess.run(
        [sys.executable, str(SCRIPT), "--input", str(input_path), "--output", str(output_path)],
        check=True,
        cwd=ROOT,
    )


def test_mask_script_masks_nested_text_and_is_idempotent(tmp_path: Path) -> None:
    source = {
        "id": "event-1",
        "summary": "담당자 kim@" + "example.com 010-" + "1234-5678",
        "description": {"notes": ["lee@" + "company.co.kr", "이름과 02-" + "123-4567"]},
        "location": "서울 / 010 " + "9876 5432",
        "creator": {"email": "pionra@gmail.com"},
        "organizer": {"email": "pionra@gmail.com"},
        "calendarId": "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com",
    }
    source_path = tmp_path / "source.json"
    output_path = tmp_path / "masked.json"
    source_path.write_text(json.dumps([source], ensure_ascii=False), encoding="utf-8")

    run_mask(source_path, output_path)
    first = output_path.read_bytes()
    run_mask(output_path, output_path)
    second = output_path.read_bytes()

    masked = json.loads(first)[0]
    assert first == second
    assert masked["summary"] == "담당자 name@example.test 010-0000-0000"
    assert masked["description"]["notes"] == ["name@example.test", "이름과 010-0000-0000"]
    assert masked["location"] == "서울 / 010-0000-0000"
    assert masked["creator"]["email"] == "pionra@gmail.com"
    assert masked["organizer"]["email"] == "pionra@gmail.com"
    assert masked["calendarId"] == source["calendarId"]


def test_only_the_exact_test_calendar_id_is_preserved() -> None:
    spec = importlib.util.spec_from_file_location(
        "contact_mask", ROOT / "backend" / "app" / "contact_mask.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    TEST_CALENDAR_ID = module.TEST_CALENDAR_ID
    mask_value = module.mask_value

    assert TEST_CALENDAR_ID == (
        "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff"
        "@group.calendar.google.com"
    )
    value = {
        "calendarId": "other-calendar@" + "group.calendar.google.com",
        "organizer": {"email": "other-calendar@" + "group.calendar.google.com"},
    }
    masked = mask_value(value)
    assert masked["calendarId"] == "name@example.test"
    assert masked["organizer"]["email"] == "name@example.test"


def test_snapshot_has_no_unapproved_contact_patterns() -> None:
    text = SNAPSHOT.read_text(encoding="utf-8")
    emails = [match.group(0) for match in EMAIL_RE.finditer(text)]
    phones = [match.group(0) for match in PHONE_RE.finditer(text)]
    assert set(emails) <= {
        "pionra@gmail.com",
        "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com",
        "name@example.test",
    }, f"unapproved emails: {sorted(set(emails))}"
    assert set(phones) <= {"010-0000-0000"}, f"unapproved phones: {sorted(set(phones))}"
    print(f"contact scan: files=fixture, excluded=uv.lock and dependency hashes, emails={len(emails)}, phones={len(phones)}")


def test_repository_has_no_unapproved_contact_patterns() -> None:
    allowed = {
        "pionra@gmail.com",
        "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com",
        "name@example.test",
    }
    excluded_names = {"uv.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"}
    tracked = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, text=True).splitlines()
    findings: list[tuple[str, str]] = []
    scanned = 0
    for relative_path in tracked:
        path = ROOT / relative_path
        if path.name in excluded_names:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        findings.extend(
            (str(path.relative_to(ROOT)), match.group(0))
            for match in EMAIL_RE.finditer(text)
            if match.group(0) not in allowed and not match.group(0).endswith(("@example.test", "@example.com"))
        )
        findings.extend((str(path.relative_to(ROOT)), match.group(0)) for match in PHONE_RE.finditer(text) if match.group(0) not in {"010-0000-0000"})
    print(f"repository contact scan: files={scanned}, excluded={sorted(excluded_names)}, findings={len(findings)}")
    assert findings == [], findings


def test_snapshot_structure_and_event_ids_are_stable_after_masking(tmp_path: Path) -> None:
    original = json.loads(
        subprocess.check_output(
            ["git", "show", "HEAD:fixtures/calendar_snapshot_2026-11-21.json"],
            cwd=ROOT,
            text=True,
        )
    )
    source_path = tmp_path / "source.json"
    output_path = tmp_path / "masked.json"
    source_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    run_mask(source_path, output_path)
    masked = json.loads(output_path.read_text(encoding="utf-8"))

    assert len(masked) == len(original)
    assert {event["id"] for event in masked} == {event["id"] for event in original}
    assert [set(event) for event in masked] == [set(event) for event in original]
    for before, after in zip(original, masked):
        for key in before:
            if key in {"summary", "location", "description"} and isinstance(before[key], str):
                expected = PHONE_RE.sub("010-0000-0000", EMAIL_RE.sub("name@example.test", before[key]))
                assert after[key] == expected
            elif key not in {"creator", "organizer"}:
                assert after[key] == before[key]
        assert after["creator"] == before["creator"]
        assert after["organizer"] == before["organizer"]
