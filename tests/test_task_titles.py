"""A task is listed under one line, like a commit subject: given, taken from the requirement, or renamed."""

import json

import pytest
from starlette.testclient import TestClient

from ccc_mcp.core.titles import short_title
from ccc_mcp.infra.errors import BridgeError
from ccc_mcp.interfaces.web import create_app


@pytest.mark.parametrize("requirement, expected", [
    ("使用者已確認重新開發並完成 DA4 CLI。TASK-0003 已取消，不可恢復。", "重新開發並完成 DA4 CLI"),
    ("DA4 CLI 新版：以 SDLC Wizard 為主要入口（使用者已確認開發）。在既有 Go 專案上做。", "DA4 CLI 新版：以 SDLC Wizard 為主要入口"),
    ("Please add CSV export to the report page. It should keep the filters.", "add CSV export to the report page"),
    ("# 修正總額四捨五入\n\n詳細說明……", "修正總額四捨五入"),
    ("The user confirmed: rebuild version 2.5 of the importer; keep data.", "rebuild version 2.5 of the importer"),
    ("", ""),
])
def test_a_title_can_be_taken_from_the_requirement(requirement, expected):
    assert short_title(requirement) == expected


def test_a_long_first_sentence_is_cut_at_a_pause_or_with_an_ellipsis():
    long = "把整個報表模組改成可以匯出多種格式，" + "並且支援非常多的篩選條件與排序方式以及排程寄送" * 3
    assert short_title(long) == "把整個報表模組改成可以匯出多種格式" or len(short_title(long)) <= 60
    assert short_title("x" * 200).endswith("…") and len(short_title("x" * 200)) <= 60


def rows(bridge):
    return {item["id"]: item["title"] for item in bridge.work_overview("demo")["singles"]}


def test_the_title_chatgpt_gives_is_kept_as_one_line_and_a_person_can_rename_it(bridge, human):
    task = bridge.create_task("demo", "使用者已確認要做。細節很多很多。", title="  新增報表匯出\n（CSV） ")["id"]
    assert rows(bridge)[task] == "新增報表匯出 （CSV）"
    assert bridge.get_task_status("demo", task)["title"] == "新增報表匯出 （CSV）"

    assert bridge.rename_task("demo", task, "匯出報表")["title"] == "匯出報表"
    assert rows(bridge)[task] == "匯出報表"
    assert bridge.task("demo", task)["requirement"] == "使用者已確認要做。細節很多很多。", "the request is not touched"
    with pytest.raises(BridgeError):
        bridge.rename_task("demo", task, "   ")
    assert len(bridge.rename_task("demo", task, "長" * 300)["title"]) <= 80


def test_without_a_given_title_the_requirement_names_the_task_even_for_older_records(bridge):
    task = bridge.create_task("demo", "Fix the rounding bug in totals. It shows on invoices.")["id"]
    assert rows(bridge)[task] == "Fix the rounding bug in totals"
    bridge.store.execute("DELETE FROM task_titles")              # a task made before titles were kept
    assert rows(bridge)[task] == "Fix the rounding bug in totals"


def test_a_new_work_round_gets_a_new_title(bridge, human):
    bridge.authorize_project_local("demo")
    first = bridge.create_task("demo", "Add login. Details.", title="Add login")["id"]
    second = bridge.create_task("demo", "Add logout. Details.", title="Add logout")["id"]
    assert first == second, "the continuous workstream reuses the task"
    assert rows(bridge)[first] == "Add logout"


def test_the_console_renames_with_its_token_and_a_backup_keeps_the_name(bridge, human):
    task = bridge.create_task("demo", "Add login. Details.")["id"]
    client = TestClient(create_app(bridge.home, token="t"))
    url = f"/api/projects/demo/tasks/{task}/rename"
    assert client.post(url, json={"title": "x"}).status_code == 401
    assert client.post(url, json={"title": "登入功能"}, headers={"X-CCC-UI-Token": "t"}).json()["title"] == "登入功能"
    bundle = json.loads(bridge.export_project_bundle("demo"))["payload"]["tables"]
    assert [row["title"] for row in bundle["task_titles"]] == ["登入功能"]


@pytest.mark.parametrize("request_text, title", [
    ("幫我的理髮店做一個線上預約頁", "幫我的理髮店做一個線上預約頁"),
    ("幫我做一個活動報名頁", "做一個活動報名頁"),
    ("請幫我把報名按鈕放大", "把報名按鈕放大"),
    ("請幫我之前做的網站加上搜尋", "幫我之前做的網站加上搜尋"),
])
def test_derived_titles_keep_possessives_and_leave_the_request_untouched(bridge, request_text, title):
    from ccc_mcp.core.work import suggest_title

    task = bridge.create_task("demo", request_text)["id"]
    assert suggest_title(request_text) == title
    assert rows(bridge)[task] == title
    if title.startswith("幫我"):
        # Stored titles created before the prefix fix should be repaired on read only.
        bridge.store.execute("UPDATE task_titles SET title=? WHERE task_id=?", (title[2:], task))
        assert rows(bridge)[task] == bridge.get_task_status("demo", task)["title"] == title
        bridge.rename_task("demo", task, "之前的需求")
        assert rows(bridge)[task] == bridge.get_task_status("demo", task)["title"] == "之前的需求"
    assert bridge.task("demo", task)["requirement"] == request_text
