"""展演活动领域服务：策划非遗展演活动，并管理临场候补单对节庆档期的领用。

候补单流程：登记候补 → 提交候补 → 确认候补 → 领用档期。
- 只有已确认、且保护单位有明确参加答复的候补单才能领用档期；
- 领用目标必须是同节庆同时间、已释放且未被重新领用的场次；
- 已到场的保护单位（节庆确认）与候补节目只能有一方获得本场举办时间，
  未获安排的一方保留原办理单，可继续申请其他场次。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.business import (
    get_inheritor_names,
    find_heritage_item_profile,
    find_festival_slot,
    slot_is_taken,
    slot_reassigned_by,
    confirmed_waitlists,
    REPLY_PENDING,
    REPLY_ATTEND,
    EXHIBITION_WAITLIST_CONFIRMED,
    EXHIBITION_SLOT_CLAIMED,
)


class ExhibitionService(BaseModuleService):
    MODULE = "exhibition"
    ENTITY = "活动方案"
    OPERATION_TERM = "策划活动"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "活动名称", "展演形式", "举办时间", "关联节庆", "参与项目", "参与传承人",
        "参演答复", "候补单号", "关联暂排编号", "登记编号", "负责人",
        "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["活动名称", "展演形式", "举办时间"]
    STATUS_ORDER = [
        "草稿", "待确认", "候补中", EXHIBITION_WAITLIST_CONFIRMED,
        EXHIBITION_SLOT_CLAIMED, "已确认", "已撤回",
    ]
    ACTION_RULES = {
        "策划活动": "已确认",
        "提交确认": "待确认",
        "提交候补": "候补中",
        "确认候补": EXHIBITION_WAITLIST_CONFIRMED,
        "领用档期": EXHIBITION_SLOT_CLAIMED,
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    TERMINAL_STATUSES = (EXHIBITION_SLOT_CLAIMED, "已确认", "已撤回")

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        inheritor = values.get("参与传承人", "")
        if inheritor:
            names = get_inheritor_names()
            if inheritor not in names:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：「{inheritor}」未在已确认传承人中找到]").strip()
        values.setdefault("关联节庆", "")
        values.setdefault("参与项目", "")
        values.setdefault("候补单号", "")
        values.setdefault("关联暂排编号", "")
        values["参演答复"] = str(values.get("参演答复") or "").strip() or REPLY_PENDING
        project = str(values.get("参与项目") or "").strip()
        if project and find_heritage_item_profile(project) is None:
            values["备注说明"] = (values.get("备注说明", "") +
                                   f"[提醒：「{project}」未在已确认非遗项目档案中找到]").strip()
        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        from app.store import store
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") in self.TERMINAL_STATUSES:
            return None, f"该{self.ENTITY}状态为「{entry.get('status')}」，本办理单不可再流转"

        if action == "提交候补":
            festival_name = str(entry.get("关联节庆") or "").strip()
            if not festival_name:
                return None, "候补节目须指定关联节庆与举办时间，才能挂入临场候补"
            if find_festival_slot(festival_name, entry["举办时间"]) is None:
                return None, f"节庆「{festival_name}」在{entry['举办时间']}没有可挂靠的档期记录"
            project = str(entry.get("参与项目") or "").strip()
            if project and find_heritage_item_profile(project) is None:
                return None, f"「{project}」不是已确认的项目档案，不能提交候补"
            existing = [
                r for r in confirmed_waitlists(festival_name, entry["举办时间"])
                if r.get("id") != entry_id and r.get("参演答复") == REPLY_ATTEND
            ]
            if existing:
                entry["备注说明"] = (entry.get("备注说明", "") +
                                       f"[提醒：该档期已有{len(existing)}张已确认候补单，最终只能一方领用]").strip()

        elif action == "确认候补":
            entry["候补单号"] = entry.get("候补单号") or self._next_waitlist_no()
            if not str(entry.get("参演答复") or "").strip():
                entry["参演答复"] = REPLY_ATTEND
                entry["备注说明"] = (entry.get("备注说明", "") +
                                       "[已确认：保护单位对本场有明确参加答复]").strip()

        elif action == "领用档期":
            error = self._check_slot_claim(entry)
            if error:
                return None, error
            festival = find_festival_slot(entry["关联节庆"], entry["举办时间"])
            entry["关联暂排编号"] = festival.get("关联暂排编号") or festival.get("登记编号") or ""
            entry["备注说明"] = (entry.get("备注说明", "") +
                                   f"[已领用：{entry['关联节庆']}{entry['举办时间']}释放档期，凭候补单{entry['候补单号']}办理]").strip()

        result, message = super()._run_action(entry_id, action)
        if result is not None:
            if result.get("status") in self.TERMINAL_STATUSES:
                result["pending"] = False
            # 已确认候补单是正常有效单据，撤回之外的候补中/已确认候补不计异常
            if result.get("status") in ("候补中", EXHIBITION_WAITLIST_CONFIRMED, EXHIBITION_SLOT_CLAIMED):
                result["abnormal"] = False
        return result, message

    def _check_slot_claim(self, entry: dict[str, Any]) -> str | None:
        if entry.get("status") != EXHIBITION_WAITLIST_CONFIRMED:
            return "只有已确认的临场候补单才能领用档期，请先确认候补"
        if not entry.get("候补单号"):
            return "候补单缺少正式单号，请先确认候补"
        if entry.get("参演答复") != REPLY_ATTEND:
            return "保护单位对本场暂无明确参演答复，不能领用档期"
        festival_name = str(entry.get("关联节庆") or "").strip()
        time_slot = entry.get("举办时间", "")
        festival = find_festival_slot(festival_name, time_slot)
        if festival is None:
            return f"节庆「{festival_name}」在{time_slot}没有档期记录，无法核对释放结果"
        if festival.get("status") != "已释放":
            return (
                f"原暂排当前状态为「{festival.get('status')}」，尚未释放；"
                "请先核实原暂排的释放结果与临场候补范围"
            )
        reassigned = slot_reassigned_by(festival_name, time_slot)
        if reassigned is not None:
            other = reassigned["entry"]
            return (
                f"该释放档期已被{other.get('登记编号') or other.get('候补单号')}重新领用，"
                "原候补单仍保留，可继续申请其他场次"
            )
        if slot_is_taken(festival_name, time_slot, exclude_id=entry.get("id")):
            return "该档期已有有效用途占用，本次不能领用；原候补单继续有效"
        return None

    @staticmethod
    def _next_waitlist_no() -> str:
        from app.store import store
        used = [
            int(str(r.get("候补单号", "")).removeprefix("HB-"))
            for r in store.rows("exhibition")
            if str(r.get("候补单号", "")).removeprefix("HB-").isdigit()
        ]
        return f"HB-{max(used, default=0) + 1:04d}"
