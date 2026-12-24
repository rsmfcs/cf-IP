from pathlib import Path


def test_update_workflow_writes_valid_scan_state_json():
    workflow_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "update.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    valid_newline = r'json.dumps(payload, ensure_ascii=False, indent=2) + "\n",'
    escaped_backslash_n = r'json.dumps(payload, ensure_ascii=False, indent=2) + "\\n",'

    assert valid_newline in workflow
    assert escaped_backslash_n not in workflow
