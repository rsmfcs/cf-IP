from pathlib import Path


def test_update_workflow_writes_valid_scan_state_json():
    workflow_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "update.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    valid_newline = r'json.dumps(payload, ensure_ascii=False, indent=2) + "\n",'
    escaped_backslash_n = r'json.dumps(payload, ensure_ascii=False, indent=2) + "\\n",'

    assert valid_newline in workflow
    assert escaped_backslash_n not in workflow


def test_update_workflow_dispatches_watchdog_after_successful_scan():
    workflow_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "update.yml"
    workflow = workflow_path.read_text(encoding="utf-8")

    assert "actions: write" in workflow
    assert "Dispatch watchdog after successful formal scan" in workflow
    assert "steps.scan.outcome == 'success' && steps.publish.outcome == 'success'" in workflow
    assert 'actions/workflows/watchdog.yml/dispatches' in workflow
    assert "GH_TOKEN: ${{ github.token }}" in workflow
