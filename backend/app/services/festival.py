"""民俗节庆领域服务：节庆暂排申请占用开放场次，确认后补入明确参加的项目。

参与项目区分“暂缺（暂排）”与“确认不参加（取消/空场）”两类情况：
- 空白参与项目只能提交节庆暂排申请；
- 取消申请办结后释放档期，并注明该时段同时纳入临场候补；
- 已明确取消的场次以“已释放/空场关闭”留存，不再显示为待补；
- 补入参与项目只接受已确认且有明确参加答复的项目档案。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app import business


class FestivalService(BaseModuleService):
    MODULE = "festival"
    ENTITY = "节庆安排"
    OPERATION_TERM = "安排节庆"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "节庆名称", "举办地点", "时间安排", "参与项目", "参与情况", "参演答复",
        "关联暂排编号", "释放范围说明", "未成原因", "登记编号", "负责人",
        "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["节庆名称", "举办地点", "时间安排"]
    STATUS_ORDER = ["草稿", "待确认", "暂排中", "已确认", "已释放", "空场关闭", "已撤回"]
    ACTION_RULES = {
        "安排节庆": "已确认",
        "提交确认": "待确认",
        "提交暂排申请": "暂排中",
        "确认参加": "已确认",
        "取消暂排": "已释放",
        "登记空场": "空场关闭",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["取消暂排", "登记空场", "撤回记录"]
    TERMINAL_STATUSES = business.FESTIVAL_TERMINAL_STATUSES

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        project = str(values.get("参与项目") or "").strip()
        reply = str(values.get("参演答复") or "").strip() or business.REPLY_PENDING
        values["参演答复"] = reply
        if project:
            # 补入项目只接受已确认的项目档案
            if business.find_heritage_item_profile(project) is None:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：「{project}」未在已确认非遗项目档案中找到，不能作为补入项目]").strip()
            values["参与情况"] = str(values.get("参与情况") or "").strip() or "拟参加"
            if reply == business.REPLY_PENDING:
                values["备注说明"] = (values.get("备注说明", "") +
                                       "[提醒：尚无明确参加答复，登记后须先确认参加方可安排节庆]").strip()
        else:
            # 空白参与项目只能暂排：暂缺参与项目，不代表确认不参加
            values["参与项目"] = ""
            values["参与情况"] = "暂缺参与项目（暂排）"
            values["备注说明"] = (values.get("备注说明", "") +
                                   "[暂排：参与项目暂缺，只能提交节庆暂排申请占用开放场次]").strip()
        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") in self.TERMINAL_STATUSES:
            return None, f"该场次状态为「{entry.get('status')}」，不得继续办理或显示为待补"

        if action == "提交暂排申请":
            if str(entry.get("参与项目") or "").strip():
                return None, "已填参与项目的安排不属于暂排范围；空白参与项目才能提交节庆暂排申请"
            if business.slot_is_taken(entry["节庆名称"], entry["时间安排"], exclude_id=entry_id):
                return None, "唯一档期已被有效用途或已领用候补单占用，暂排申请不能再占用该开放场次"

        elif action == "确认参加":
            project = str(entry.get("参与项目") or "").strip()
            if not project:
                return None, "参与项目仍为空白，不能确认参加；请先补入已确认且有明确参加意愿的项目档案"
            if business.find_heritage_item_profile(project) is None:
                return None, f"「{project}」不是已确认的项目档案，不能补入本场节庆"
            if entry.get("参演答复") != business.REPLY_ATTEND:
                return None, "该项目对本场节庆暂无明确参加答复；不能拿另一场的回应作为本场报名依据"
            if business.slot_is_taken(entry["节庆名称"], entry["时间安排"], exclude_id=entry_id):
                return None, "该档期已被有效用途或已领用候补单占用，请先核实原暂排的释放结果再确认参加"

        elif action == "取消暂排":
            if entry.get("status") != "暂排中":
                return None, "只有暂排中的节庆安排可以提交取消申请"
            note = (
                f"释放范围：{entry['时间安排']} 时段同时纳入临场候补，"
                "已释放时间不再延续原排期承诺"
            )
            entry["释放范围说明"] = note
            entry["参与情况"] = "确认不参加（暂排已取消）"

        elif action == "登记空场":
            reason = str(entry.get("未成原因") or "").strip()
            if not reason:
                return None, "空场须记录未成的确切原因后才能关闭场次"
            entry["参与情况"] = "确认不参加（空场）"
            if entry.get("status") == "暂排中":
                entry["释放范围说明"] = (
                    f"释放范围：{entry['时间安排']} 时段同时纳入临场候补，"
                    "已释放时间不再延续原排期承诺"
                )

        elif action == "安排节庆":
            # 直接安排也须满足项目与答复要求，并遵守唯一档期
            project = str(entry.get("参与项目") or "").strip()
            if not project or business.find_heritage_item_profile(project) is None:
                return None, "安排节庆须关联已确认的项目档案"
            if entry.get("参演答复") != business.REPLY_ATTEND:
                return None, "安排节庆须有保护单位对本场的明确参加答复"
            if business.slot_is_taken(entry["节庆名称"], entry["时间安排"], exclude_id=entry_id):
                return None, "该档期已被有效用途或已领用候补单占用，无法重复安排"

        result, message = super()._run_action(entry_id, action)
        if result is not None and result.get("status") in self.TERMINAL_STATUSES:
            # 已取消/空场/撤回的场次不得仍显示为待补
            result["pending"] = False
        return result, message
