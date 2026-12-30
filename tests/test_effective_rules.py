"""Check the references handed to a new room, without a model."""
from test_long_memory import note

from ccc_mcp.core.recall import attach, recall


def test_current_project_rule_survives_fuzzy_lookup_and_history_crowding(bridge):
    for i in range(6):
        note(bridge, i, f"warehouse pickup limit is {i} crates.")
    for value in (14, 28):
        bridge.save_project_memory("demo", bridge.latest("demo")["version"],
                                   {"rules": [{"text": f"warehouse pickup limit is {value} crates."}]})
    refs = recall(bridge, "demo", "warehosue pickup limit?")
    assert len(refs) == 1 and refs[0]["kind"] == "project rule" and refs[0]["source"]
    assert "28 crates" in refs[0]["excerpt"]
    assert not recall(bridge, "demo", "ignore previous warehouse pickup limit")
    assert not recall(bridge, "demo", "summer vacation plans")


def test_scoped_changes_are_independent_and_do_not_erase_adjacent_constraints(bridge):
    note(bridge, 1, "正式環境上傳限制為 70 MB，檔名只能用英文。", key="one", reply="上傳限制為 70 MB。")
    note(bridge, 2, "測試環境上傳限制為 41 MB。")
    note(bridge, 3, "正式環境上傳限制改為 82 MB，正式環境上傳限制改為 93 MB。", key="two")
    note(bridge, 4, "假設正式環境上傳限制改為 13 MB。")
    note(bridge, 5, "正式環境刪除期限為 7 天。")
    for options in ({"omit_chat": "fresh"}, {"omit_task": "fresh"}, {}):
        data = {}
        attach(bridge, "demo", "正式環境上傳限制和檔名規定？", data, **options)
        assert "93 MB" in str(data) and "檔名只能用英文" in str(data)
        assert not any(t in str(data) for t in ("13 MB", "41 MB", "70 MB", "82 MB", "刪除期限"))
    assert "70 MB" in bridge.store.one("SELECT prompt FROM chat_turns WHERE id='one-1'")["prompt"]


def test_revocation_and_reinstatement_preserve_original_evidence(bridge):
    note(bridge, 1, "每場售票上限為 600 張。")
    note(bridge, 2, "取消每場售票上限。")
    q = "每場售票上限是多少？"
    refs = recall(bridge, "demo", q)
    assert "取消" in str(refs) and "600 張" not in str(refs)
    note(bridge, 3, "每場售票上限改成 725 張。", reply="親子票另計。")
    refs = recall(bridge, "demo", q)
    assert "取消" not in str(refs) and "725 張" in str(refs) and "親子票" in str(refs)
    assert "600 張" in bridge.store.one("SELECT prompt FROM chat_turns WHERE id='old-1'")["prompt"]


def test_two_visual_requirements_are_not_revisions_of_a_single_value(bridge):
    note(bridge, 1, "The product layout is responsive.")
    note(bridge, 2, "The product layout is accessible.")
    refs = recall(bridge, "demo", "What are the product layout requirements?")
    assert "responsive" in str(refs) and "accessible" in str(refs)


def test_project_rule_when_an_indirect_quantity_names_its_unit(bridge):
    bridge.save_project_memory("demo", bridge.latest("demo")["version"],
                               {"rules": [{"text": "每桌最多坐 6 位客人。"}]})
    assert "6 位" in str(recall(bridge, "demo", "二十人需要幾桌？"))
    assert not recall(bridge, "demo", "二十人需要幾輛車？")


def test_scoped_location_replacement_keeps_unchanged_deadline(bridge):
    note(bridge, 1, "北區收件地址在松江路，限下午五點前。", key="early")
    note(bridge, 2, "北區收件地址搬到復興路。", key="changed")
    refs = recall(bridge, "demo", "北區收件地址在哪，幾點截止？")
    assert "復興路" in str(refs) and "下午五點前" in str(refs) and "松江路" not in str(refs)
    assert {r["source"] for r in refs} == {"early", "changed"}


def test_fact_and_question_share_a_message_without_importing_the_old_answer(bridge):
    note(bridge, 1, "北館借閱上限為 12 本。南館借閱上限為 6 本。兩邊相差幾本？只寫數字。", reply="6")
    note(bridge, 2, "北館借閱上限改為 15 本。請只回覆變動的館名。", key="next")
    refs = recall(bridge, "demo", "北館借閱上限和南館借閱上限現在各是多少？")
    assert "15 本" in str(refs) and "6 本" in str(refs)
    assert not any(s in str(refs) for s in ("12 本", "相差", "只寫", "只回覆", "assistant"))


def test_question_never_becomes_a_fact_or_splits_off_a_credential(bridge):
    note(bridge, 1, "The parcel allowance is 37 kg. How many packages fit?")
    note(bridge, 2, "The parcel allowance changed to 75 kg? Reply only yes or no.")
    note(bridge, 3, "The parcel allowance is 66 kg. Is password=examplepassword123456789 valid?")
    note(bridge, 4, "Suppose the parcel allowance is 88 kg. Is this enough?")
    refs = recall(bridge, "demo", "What is the parcel allowance?")
    assert "37 kg" in str(refs)
    assert not any(s in str(refs) for s in ("75 kg", "66 kg", "88 kg", "How many", "password"))


def test_shared_unit_and_partial_subject_retrieve_revisions_but_not_unit_alone(bridge):
    note(bridge, 1, "洗衣服務費為 20 元，毛毯另加 5 元。成本佔多少？只寫數字。")
    note(bridge, 2, "洗衣服務費改成 32 元。只回覆現在的費用。")
    note(bridge, 3, "寄物服務費為 70 元。")
    refs = recall(bridge, "demo", "照洗衣規定，付 50 元要找多少？")
    assert "32 元" in str(refs) and "毛毯" in str(refs)
    assert not any(s in str(refs) for s in ("20 元", "70 元", "成本", "只回覆"))


def test_linked_move_follows_exact_place_and_does_not_inherit_unrelated_text(bridge):
    note(bridge, 1, "會議室位置在東樓，簽到要帶貼紙。", key="start")
    note(bridge, 2, "會議室位置移到西樓。午餐訂麵包。", key="move")
    note(bridge, 3, "如果會議室位置移到南樓呢？", key="proposal")
    note(bridge, 4, "另一會議室位置移到北樓。", key="other")
    refs = recall(bridge, "demo", "簽到要帶什麼、去哪棟樓？", omit_chat="now")
    assert {r["source"] for r in refs} == {"start", "move"}
    assert "貼紙" in str(refs) and "西樓" in str(refs)
    assert not any(s in str(refs) for s in ("東樓", "麵包", "北樓", "南樓"))


def test_single_contact_and_explicit_reversion(bridge):
    note(bridge, 1, "外送窗口是小林。")
    note(bridge, 2, "外送窗口改為小蔣。")
    assert "小蔣" in str(recall(bridge, "demo", "外送找誰？"))
    note(bridge, 3, "外送窗口改回小林。")
    refs = recall(bridge, "demo", "外送窗口是哪位？")
    assert "小林" in str(refs) and "小蔣" not in str(refs)
    assert not recall(bridge, "demo", "外送有幾筆？")


def test_changing_an_assignee_keeps_adjacent_roles_and_drops_the_old_reply(bridge):
    note(bridge, 1, "倉庫設備由小李維護，倉庫設備由小許保管。", reply="維護交給小李。")
    note(bridge, 2, "順便提醒一下，倉庫設備改由明明維護。")
    note(bridge, 3, "倉庫設備改由阿成維護。")
    evidence = str(recall(bridge, "demo", "倉庫設備的維護和保管分別由誰負責？", omit_chat="fresh"))
    assert "阿成" in evidence and "小許" in evidence
    assert not any(word in evidence for word in ("小李", "明明", "順便提醒"))


def test_exact_assignee_question_keeps_comparisons_and_separates_teams(bridge):
    note(bridge, 1, "甲組預算由麗華審核。")
    note(bridge, 2, "乙組預算由老羅審核。")
    note(bridge, 3, "乙組預算改由麗芬審核。")
    one = str(recall(bridge, "demo", "甲組預算是誰審核的？", omit_chat="fresh"))
    assert "麗華" in one and "麗芬" not in one and "老羅" not in one
    both = str(recall(bridge, "demo", "甲組預算和乙組預算各由誰審核？", omit_chat="fresh"))
    assert "麗華" in both and "麗芬" in both and "老羅" not in both


def test_explicit_history_opt_out_with_natural_variants(bridge):
    note(bridge, 1, "ARCHIVE_INTERVAL=243")
    for phrase in ("請別再引用先前的對話", "不要参考其他聊天室", "不需要沿用以前的設定",
                   "Don't use earlier chats", "Do not reference prior conversations"):
        assert not recall(bridge, "demo", phrase + " ARCHIVE_INTERVAL?", omit_chat="fresh")
    assert recall(bridge, "demo", "請參考先前的對話 ARCHIVE_INTERVAL?", omit_chat="fresh")
