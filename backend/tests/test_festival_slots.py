"""节庆暂排申请与展演临场候补的工作流测试。

覆盖：
- 空白参与项目只能暂排，已取消场次不得再显示为待补；
- 同一节庆唯一档期的争用与释放（释放范围纳入临场候补）；
- 空场须登记未成原因；
- 补入项目只接受已确认且明确参加的项目档案，不能拿另一场回应报名；
- 已确认候补单领用释放档期，未获安排一方原办理单继续有效；
- 释放档期跟踪查询接口。
"""
from __future__ import annotations

import os
import tempfile

import pytest

os.environ["WORKBENCH_DB"] = ":memory:"


@pytest.fixture(autouse=True)
def reset_store():
    from app.store import store
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
    tmp.close()
    os.environ["WORKBENCH_DB"] = tmp.name
    store.path = type(store.path)(tmp.name)
    store.__init__()
    yield
    if os.path.exists(tmp.name):
        os.unlink(tmp.name)


def _confirmed_project(name: str = "皮影戏") -> None:
    from app.services.heritage_item import HeritageItemService
    svc = HeritageItemService()
    entry, missing = svc.create_entry(
        {"项目名称": name, "所属类别": "传统戏剧", "申报地区": "陕西省"}
    )
    assert not missing
    result, _ = svc.run_action(entry["id"], "录入项目")
    assert result["status"] == "已确认"


def _patch(module: str, entry_id: int, **fields) -> None:
    """在写事务内修改记录（直接改返回对象不会随事务落库）。"""
    from app.store import store
    with store.edit(module):
        row = store.find(module, entry_id)
        assert row is not None
        row.update(fields)


def _make_festival(**overrides):
    from app.services.festival import FestivalService
    # 使用测试专用节庆名，避免与种子数据的“中秋雅集”档期冲突
    values = {"节庆名称": "测试节庆·金秋展演", "举办地点": "测试文化广场", "时间安排": "2027-10-04"}
    values.update(overrides)
    svc = FestivalService()
    entry, missing = svc.create_entry(values)
    assert not missing
    return svc, entry


# ---- 民俗节庆：暂排、取消、空场 ----

def test_blank_participation_is_tentative_only():
    from app.services.festival import FestivalService
    svc, entry = _make_festival()
    assert entry["参与情况"] == "暂缺参与项目（暂排）"
    eid = entry["id"]

    # 空白参与项目不能直接确认参加
    result, msg = svc.run_action(eid, "确认参加")
    assert result is None
    assert "空白" in msg

    # 只能提交暂排申请
    result, msg = svc.run_action(eid, "提交暂排申请")
    assert result is not None
    assert result["status"] == "暂排中"
    assert result["pending"] is True


def test_unique_slot_rejects_second_tentative_application():
    svc, first = _make_festival(登记编号="FEST-A")
    svc.run_action(first["id"], "提交暂排申请")

    _, second = _make_festival(登记编号="FEST-B")
    result, msg = svc.run_action(second["id"], "提交暂排申请")
    assert result is None
    assert "唯一档期" in msg


def test_cancel_tentative_releases_slot_and_leaves_waitlist_pool():
    from app.business import trace_festival_slot, FESTIVAL_TERMINAL_STATUSES
    svc, entry = _make_festival(登记编号="FEST-0010")
    svc.run_action(entry["id"], "提交暂排申请")

    # 非暂排中状态不能取消
    _, draft = _make_festival(时间安排="2026-10-05", 登记编号="FEST-0011")
    result, _ = svc.run_action(draft["id"], "取消暂排")
    assert result is None

    result, msg = svc.run_action(entry["id"], "取消暂排")
    assert result is not None
    assert result["status"] == "已释放"
    assert result["pending"] is False  # 已取消场次不得仍显示为待补
    assert "临场候补" in result["释放范围说明"]
    assert "确认不参加" in result["参与情况"]

    trace = trace_festival_slot("测试节庆·金秋展演", "2027-10-04")
    assert trace["已释放"] is True
    assert trace["已重新领用"] is False

    # 已释放记录是终态，任何后续动作都被拒绝
    result, msg = svc.run_action(entry["id"], "提交暂排申请")
    assert result is None
    assert "待补" in msg
    assert result is None
    assert svc.get_entry(entry["id"])["status"] in FESTIVAL_TERMINAL_STATUSES


def test_empty_slot_requires_reason_and_closes():
    svc, entry = _make_festival(时间安排="2026-10-06", 登记编号="FEST-0020")

    # 空场必须记录未成原因
    result, msg = svc.run_action(entry["id"], "登记空场")
    assert result is None
    assert "未成" in msg

    _patch("festival", entry["id"], 未成原因="演出团队因暴雨无法到场")
    result, msg = svc.run_action(entry["id"], "登记空场")
    assert result is not None
    assert result["status"] == "空场关闭"
    assert result["pending"] is False
    assert "空场" in result["参与情况"]


def test_project_admission_requires_confirmed_profile_and_own_reply():
    _confirmed_project("皮影戏")
    svc, entry = _make_festival(
        参与项目="皮影戏", 参演答复="暂未答复", 时间安排="2026-10-07", 登记编号="FEST-0030",
    )

    # 暂无本场明确答复：不能拿另一场的回应作为本场报名
    result, msg = svc.run_action(entry["id"], "确认参加")
    assert result is None
    assert "参加答复" in msg

    _patch("festival", entry["id"], 参演答复="已答复参加")
    result, msg = svc.run_action(entry["id"], "确认参加")
    assert result is not None
    assert result["status"] == "已确认"
    assert result["pending"] is False


def test_unconfirmed_project_cannot_be_admitted():
    # 不录入项目档案：补入时被拒
    svc, entry = _make_festival(
        参与项目="不存在的项目", 参演答复="已答复参加",
        时间安排="2026-10-08", 登记编号="FEST-0040",
    )
    result, msg = svc.run_action(entry["id"], "确认参加")
    assert result is None
    assert "项目档案" in msg


def test_other_festival_reply_cannot_serve_this_festival():
    _confirmed_project("皮影戏")
    # 第一场：明确答复并确认参加
    svc, first = _make_festival(
        节庆名称="端午庙会", 时间安排="2026-06-10",
        参与项目="皮影戏", 参演答复="已答复参加", 登记编号="FEST-D1",
    )
    result, _ = svc.run_action(first["id"], "确认参加")
    assert result["status"] == "已确认"

    # 第二场：同一项目没有给本场答复，不能借用第一场的回应
    _, second = _make_festival(
        节庆名称="中秋雅集", 时间安排="2026-10-09",
        参与项目="皮影戏", 参演答复="暂未答复", 登记编号="FEST-M1",
    )
    result, msg = svc.run_action(second["id"], "确认参加")
    assert result is None
    assert "另一场" in msg


# ---- 展演活动：临场候补单与档期领用 ----

def _make_waitlist(slot: str = "2027-10-04", festival: str = "测试节庆·金秋展演"):
    from app.services.exhibition import ExhibitionService
    svc = ExhibitionService()
    entry, missing = svc.create_entry({
        "活动名称": "皮影戏候补专场", "展演形式": "专场展演",
        "举办时间": slot, "关联节庆": festival, "参与项目": "皮影戏",
        "参演答复": "已答复参加",
    })
    assert not missing
    return svc, entry


def test_waitlist_flow_and_claim_released_slot():
    from app.business import trace_festival_slot, slot_reassigned_by
    _confirmed_project("皮影戏")

    # 节庆暂排 → 取消释放
    fsvc, festival = _make_festival(登记编号="FEST-0100")
    fsvc.run_action(festival["id"], "提交暂排申请")
    fsvc.run_action(festival["id"], "取消暂排")

    # 候补单：草稿不能直接领用
    esvc, waitlist = _make_waitlist()
    result, msg = esvc.run_action(waitlist["id"], "领用档期")
    assert result is None
    assert "已确认的临场候补单" in msg

    # 提交候补 → 确认候补（生成候补单号）
    result, _ = esvc.run_action(waitlist["id"], "提交候补")
    assert result["status"] == "候补中"
    result, _ = esvc.run_action(waitlist["id"], "确认候补")
    assert result["status"] == "已确认候补"
    assert result["候补单号"].startswith("HB-")

    # 领用释放档期
    result, msg = esvc.run_action(waitlist["id"], "领用档期")
    assert result is not None
    assert result["status"] == "已领用"
    assert result["pending"] is False
    assert result["关联暂排编号"] == "FEST-0100"

    trace = trace_festival_slot("测试节庆·金秋展演", "2027-10-04")
    assert trace["已重新领用"] is True
    assert trace["领用方模块"] == "exhibition"
    assert slot_reassigned_by("测试节庆·金秋展演", "2027-10-04")["entry"]["id"] == waitlist["id"]


def test_claim_requires_released_slot():
    _confirmed_project("皮影戏")
    # 暂排仍占用，未释放
    fsvc, festival = _make_festival(时间安排="2026-11-01", 登记编号="FEST-0200")
    fsvc.run_action(festival["id"], "提交暂排申请")

    esvc, waitlist = _make_waitlist(slot="2026-11-01")
    esvc.run_action(waitlist["id"], "提交候补")
    esvc.run_action(waitlist["id"], "确认候补")

    result, msg = esvc.run_action(waitlist["id"], "领用档期")
    assert result is None
    assert "尚未释放" in msg
    # 领用失败后原办理单仍有效
    assert esvc.get_entry(waitlist["id"])["status"] == "已确认候补"


def test_claim_requires_explicit_reply():
    _confirmed_project("皮影戏")
    fsvc, festival = _make_festival(时间安排="2026-11-02", 登记编号="FEST-0300")
    fsvc.run_action(festival["id"], "提交暂排申请")
    fsvc.run_action(festival["id"], "取消暂排")

    esvc, waitlist = _make_waitlist(slot="2026-11-02")
    esvc.run_action(waitlist["id"], "提交候补")
    esvc.run_action(waitlist["id"], "确认候补")
    # 确认候补后再记录保护单位对本场的明确不参加情形：无确切参演答复不得领用
    _patch("exhibition", waitlist["id"], 参演答复="暂未答复")
    result, msg = esvc.run_action(waitlist["id"], "领用档期")
    assert result is None
    assert "参演答复" in msg


def test_only_one_party_keeps_the_slot_loser_keeps_order():
    _confirmed_project("皮影戏")
    fsvc, festival = _make_festival(登记编号="FEST-0400")
    fsvc.run_action(festival["id"], "提交暂排申请")
    fsvc.run_action(festival["id"], "取消暂排")

    # 两张已确认候补单争用同一档期
    esvc, first = _make_waitlist()
    esvc.run_action(first["id"], "提交候补")
    esvc.run_action(first["id"], "确认候补")

    second, missing = esvc.create_entry({
        "活动名称": "皮影戏另一场节目", "展演形式": "巡游展演",
        "举办时间": "2027-10-04", "关联节庆": "测试节庆·金秋展演", "参与项目": "皮影戏",
        "参演答复": "已答复参加",
    })
    assert not missing
    esvc.run_action(second["id"], "提交候补")
    esvc.run_action(second["id"], "确认候补")

    result, _ = esvc.run_action(first["id"], "领用档期")
    assert result["status"] == "已领用"

    # 第二张候补单不能再领用，但办理单保留
    result, msg = esvc.run_action(second["id"], "领用档期")
    assert result is None
    assert "重新领用" in msg or "占用" in msg
    assert esvc.get_entry(second["id"])["status"] == "已确认候补"

    # 节庆侧也不能再把同档期确认给已到场保护单位
    _, new_f = _make_festival(参与项目="皮影戏", 参演答复="已答复参加",
                              时间安排="2027-10-04", 登记编号="FEST-0401")
    result, msg = fsvc.run_action(new_f["id"], "确认参加")
    assert result is None
    assert "占用" in msg


def test_waitlist_must_reference_known_festival_slot():
    _confirmed_project("皮影戏")
    from app.services.exhibition import ExhibitionService
    svc = ExhibitionService()
    entry, _ = svc.create_entry({
        "活动名称": "无挂靠候补", "展演形式": "专场展演",
        "举办时间": "2026-12-01", "关联节庆": "不存在的节庆",
        "参与项目": "皮影戏", "参演答复": "已答复参加",
    })
    result, msg = svc.run_action(entry["id"], "提交候补")
    assert result is None
    assert "档期记录" in msg


def test_reconfirmed_unit_takes_slot_before_waitlist_claim():
    """释放后保护单位确认到场可重新获得空位；此后候补单不能再领用。"""
    _confirmed_project("皮影戏")
    fsvc, tentative = _make_festival(登记编号="FEST-0500")
    fsvc.run_action(tentative["id"], "提交暂排申请")
    fsvc.run_action(tentative["id"], "取消暂排")

    # 候补单已确认但尚未领用
    esvc, waitlist = _make_waitlist(slot="2027-10-04", festival="测试节庆·金秋展演")
    esvc.run_action(waitlist["id"], "提交候补")
    esvc.run_action(waitlist["id"], "确认候补")

    # 原保护单位确定到场，按已确认项目档案与本场明确答复补入节目
    _, arrived = _make_festival(
        参与项目="皮影戏", 参演答复="已答复参加", 登记编号="FEST-0501",
    )
    result, msg = fsvc.run_action(arrived["id"], "确认参加")
    assert result is not None
    assert result["status"] == "已确认"

    # 响应中断后仍可查到原暂排已被节庆侧重新领用
    from app.business import trace_festival_slot
    trace = trace_festival_slot("测试节庆·金秋展演", "2027-10-04")
    assert trace["已释放"] is True
    assert trace["已重新领用"] is True
    assert trace["领用方模块"] == "festival"

    # 候补节目未获本场安排，原办理单保留，可继续申请其他场次
    result, msg = esvc.run_action(waitlist["id"], "领用档期")
    assert result is None
    assert "重新领用" in msg
    assert esvc.get_entry(waitlist["id"])["status"] == "已确认候补"


def test_normal_exhibition_planning_still_confirms():
    from app.services.exhibition import ExhibitionService
    svc = ExhibitionService()
    entry, _ = svc.create_entry({
        "活动名称": "常规策划展演", "展演形式": "剧场展演", "举办时间": "2026-12-20",
    })
    result, msg = svc.run_action(entry["id"], "策划活动")
    assert result is not None
    assert result["status"] == "已确认"
    assert result["pending"] is False


# ---- HTTP 接口 ----

@pytest.fixture
def client(reset_store):
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


def test_festival_slot_trace_api(client):
    _confirmed_project("皮影戏")
    created = client.post("/api/festival", json={"values": {
        "节庆名称": "测试节庆·金秋展演", "举办地点": "测试文化广场", "时间安排": "2027-10-04",
    }})
    fid = created.json()["entry"]["id"]
    client.post(f"/api/festival/{fid}/actions", json={"action": "提交暂排申请"})
    client.post(f"/api/festival/{fid}/actions", json={"action": "取消暂排"})

    resp = client.get("/api/business/festival-slot",
                      params={"festival": "测试节庆·金秋展演", "time": "2027-10-04"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["已释放"] is True
    assert data["已重新领用"] is False

    assert client.get("/api/business/festival-slot",
                      params={"festival": "未知节庆", "time": "2027-10-04"}).status_code == 404

    listed = client.get("/api/business/released-slots")
    assert listed.status_code == 200
    assert any(item["时间安排"] == "2027-10-04" for item in listed.json())


def test_full_slot_claim_over_http(client):
    # 项目档案
    h = client.post("/api/heritage_item", json={"values": {
        "项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省",
    }})
    hid = h.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{hid}/actions", json={"action": "录入项目"})

    # 暂排 → 释放
    f = client.post("/api/festival", json={"values": {
        "节庆名称": "测试节庆·金秋展演", "举办地点": "测试文化广场", "时间安排": "2027-10-04",
    }})
    fid = f.json()["entry"]["id"]
    assert client.post(f"/api/festival/{fid}/actions",
                       json={"action": "提交暂排申请"}).json()["ok"] is True
    assert client.post(f"/api/festival/{fid}/actions",
                       json={"action": "取消暂排"}).json()["ok"] is True

    # 候补 → 确认 → 领用
    e = client.post("/api/exhibition", json={"values": {
        "活动名称": "皮影戏候补专场", "展演形式": "专场展演",
        "举办时间": "2027-10-04", "关联节庆": "测试节庆·金秋展演",
        "参与项目": "皮影戏", "参演答复": "已答复参加",
    }})
    eid = e.json()["entry"]["id"]
    client.post(f"/api/exhibition/{eid}/actions", json={"action": "提交候补"})
    client.post(f"/api/exhibition/{eid}/actions", json={"action": "确认候补"})
    claim = client.post(f"/api/exhibition/{eid}/actions", json={"action": "领用档期"})
    assert claim.json()["ok"] is True
    assert claim.json()["entry"]["status"] == "已领用"

    trace = client.get("/api/business/festival-slot",
                       params={"festival": "测试节庆·金秋展演", "time": "2027-10-04"}).json()
    assert trace["已重新领用"] is True
    assert trace["领用方模块"] == "exhibition"
