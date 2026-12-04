"""跨模块业务规则引擎：所有模块间的联动校验、工作流约束和聚合逻辑。"""
from __future__ import annotations

from typing import Any

from app.store import store

# ---- 濒危等级映射 ----
ENDANGER_LEVELS = ["安全", "关注", "濒危", "严重濒危", "已消失"]
ENDANGER_FUNDING_MULTIPLIER = {
    "安全": 1.0,
    "关注": 1.5,
    "濒危": 3.0,
    "严重濒危": 5.0,
    "已消失": 10.0,
}
BASE_FUNDING = 100000  # 基础拨款额度（元）

# ---- 传承人级别 ----
INHERITOR_LEVELS = ["县级", "市级", "省级", "国家级", "世界级"]
LEVEL_TRAINING_QUOTA = {
    "县级": 2,
    "市级": 5,
    "省级": 10,
    "国家级": 15,
    "世界级": 20,
}


def get_heritage_item_names() -> list[str]:
    """获取所有已确认的非遗项目名称列表，供前端下拉框参考。"""
    rows = store.rows("heritage_item")
    return list({r.get("项目名称", "") for r in rows if r.get("status") == "已确认" and r.get("项目名称")})


def get_confirmed_inheritors() -> list[dict[str, Any]]:
    """获取所有已确认传承人。"""
    return [r for r in store.rows("inheritor") if r.get("status") == "已确认"]


def get_inheritor_names() -> list[str]:
    """获取已确认传承人姓名列表。"""
    return [r.get("姓名", "") for r in get_confirmed_inheritors() if r.get("姓名")]


def get_workshop_names() -> list[str]:
    """获取已确认传习所名称列表。"""
    return [r.get("场所名称", "") for r in store.rows("workshop")
            if r.get("status") == "已确认" and r.get("场所名称")]


def get_document_titles() -> list[str]:
    """获取已确认文献标题列表。"""
    return [r.get("文献标题", "") for r in store.rows("documentation")
            if r.get("status") == "已确认" and r.get("文献标题")]


# ---- 跨模块校验规则 ----

def validate_heritage_item_for_inheritor(project_name: str) -> str | None:
    """传承人认定时：必须关联到已确认的非遗项目。"""
    items = get_heritage_item_names()
    if project_name not in items:
        return f"「{project_name}」未在已确认的非遗项目中找到，请先在非遗项目模块录入并确认该项目"
    return None


def validate_inheritor_for_skill_record(inheritor_name: str) -> str | None:
    """技艺实录时：记录人必须是已确认的传承人。"""
    names = get_inheritor_names()
    if inheritor_name not in names:
        return f"「{inheritor_name}」未在传承人名录中找到，请先在传承人名录模块认定该传承人"
    return None


def validate_inheritor_for_training(master_name: str) -> str | None:
    """授徒登记时：师傅必须是已确认的传承人。"""
    inheritors = get_confirmed_inheritors()
    master = next((r for r in inheritors if r.get("姓名") == master_name), None)
    if not master:
        return f"「{master_name}」未在传承人名录中找到，请先在传承人名录模块认定该传承人"
    return None


def get_training_quota(master_name: str) -> int:
    """根据传承人级别获取授徒名额上限。"""
    inheritors = get_confirmed_inheritors()
    master = next((r for r in inheritors if r.get("姓名") == master_name), None)
    if not master:
        return 0
    level = master.get("认定级别", "县级")
    return LEVEL_TRAINING_QUOTA.get(level, 2)


def count_master_trainings(master_name: str) -> int:
    """统计某传承人当前的授徒记录数。"""
    return sum(1 for r in store.rows("training")
               if r.get("师傅姓名") == master_name and r.get("status") != "已撤回")


def validate_training_quota(master_name: str) -> str | None:
    """检查授徒名额是否已满。"""
    quota = get_training_quota(master_name)
    current = count_master_trainings(master_name)
    if current >= quota:
        return f"「{master_name}」当前授徒名额已满（上限{quota}人），无法继续登记"
    return None


def validate_workshop_for_training(workshop_name: str) -> str | None:
    """授徒登记时：可关联到传习所。"""
    names = get_workshop_names()
    if workshop_name and workshop_name not in names:
        return f"「{workshop_name}」未在已确认传习所中找到"
    return None


def validate_survey_for_endangerment(survey_object: str) -> str | None:
    """濒危评估时：评估对象应在田野调查中有记录。"""
    survey_objects = [r.get("调查对象", "") for r in store.rows("survey")
                      if r.get("status") == "已确认" and r.get("调查对象")]
    if survey_object not in survey_objects:
        return f"「{survey_object}」未在已确认的田野调查中找到，建议先进行田野调查"
    return None


def get_endangerment_level(project_name: str) -> str | None:
    """获取项目的濒危等级。"""
    assessments = [r for r in store.rows("endangerment")
                   if r.get("评估项目") == project_name and r.get("status") == "已确认"]
    if not assessments:
        return None
    levels = [a.get("濒危等级", "") for a in assessments]
    # 返回最高等级
    for level in reversed(ENDANGER_LEVELS):
        if level in levels:
            return level
    return levels[0] if levels else None


def calculate_funding_priority(project_name: str) -> dict[str, Any]:
    """根据濒危等级计算拨款优先级和推荐金额。"""
    level = get_endangerment_level(project_name)
    multiplier = ENDANGER_FUNDING_MULTIPLIER.get(level, 1.0) if level else 1.0
    recommended = BASE_FUNDING * multiplier
    return {
        "project": project_name,
        "endanger_level": level or "未评估",
        "priority": "高" if multiplier >= 3.0 else "中" if multiplier >= 1.5 else "低",
        "recommended_funding": recommended,
        "multiplier": multiplier,
    }


def validate_documentation_for_digital_archive(source_file: str) -> str | None:
    """数字档案提交时：源文件应对应已确认的文献档案。"""
    docs = get_document_titles()
    if source_file and source_file not in docs:
        return f"「{source_file}」未在已确认文献档案中找到，请先在文献档案模块编目入库"
    return None


def validate_documentation_for_restoration(restore_target: str) -> str | None:
    """修复保护时：修复对象应对应已确认的文献条目。"""
    docs = get_document_titles()
    if restore_target and restore_target not in docs:
        return f"「{restore_target}」未在已确认文献档案中找到"
    return None


def get_products_for_cooperation(product_name: str) -> list[dict[str, Any]]:
    """合作交流时：确认关联的文创产品。"""
    return [r for r in store.rows("product_dev")
            if r.get("产品名称") == product_name and r.get("status") == "已确认"]


def get_cooperations_for_rights(cooperation_partner: str) -> list[dict[str, Any]]:
    """知识产权登记时：确认关联的合作协议。"""
    return [r for r in store.rows("cooperation")
            if r.get("合作方") == cooperation_partner and r.get("status") == "已确认"]


# ---- 年度报告聚合 ----

def aggregate_annual_data(year: str) -> dict[str, Any]:
    """聚合所有模块数据生成年度报告概览。"""
    modules = [
        "heritage_item", "inheritor", "skill_record", "workshop",
        "training", "exhibition", "survey", "endangerment", "funding",
        "audit", "documentation", "restoration", "product_dev",
        "festival", "digital_archive", "cooperation", "rights",
    ]
    summary = {}
    total_confirmed = 0
    total_funding = 0.0
    endangered_count = 0

    for mod in modules:
        rows = store.rows(mod)
        confirmed = [r for r in rows if r.get("status") == "已确认"]
        total_confirmed += len(confirmed)
        summary[mod] = {
            "total": len(rows),
            "confirmed": len(confirmed),
            "pending": sum(1 for r in rows if r.get("pending")),
        }

    # 资金统计
    funding_rows = store.rows("funding")
    for r in funding_rows:
        if r.get("status") == "已确认":
            amt = r.get("拨付金额", 0)
            if isinstance(amt, (int, float)):
                total_funding += float(amt)

    # 濒危统计
    endanger_rows = store.rows("endangerment")
    for r in endanger_rows:
        if r.get("status") == "已确认" and r.get("濒危等级") in ("濒危", "严重濒危", "已消失"):
            endangered_count += 1

    return {
        "report_year": year,
        "total_modules": len(modules),
        "total_confirmed_records": total_confirmed,
        "total_funding": total_funding,
        "endangered_items": endangered_count,
        "module_summary": summary,
    }


# ---- 修复触发规则 ----

def check_survey_triggers_restoration(survey_findings: str) -> bool:
    """田野调查发现病害相关内容时，触发修复建议。"""
    triggers = ["病害", "破损", "虫蛀", "霉变", "风化", "褪色", "开裂", "脱落", "腐朽"]
    return any(t in survey_findings for t in triggers)


def get_restoration_recommendations() -> list[dict[str, Any]]:
    """从田野调查中提取需要修复的建议列表。"""
    surveys = [r for r in store.rows("survey")
               if r.get("status") == "已确认"]
    recommendations = []
    for s in surveys:
        findings = s.get("发现内容", "")
        if check_survey_triggers_restoration(findings):
            # 检查是否已有修复记录
            existing = any(
                r.get("修复对象") == s.get("调查对象") and r.get("status") == "已确认"
                for r in store.rows("restoration")
            )
            if not existing:
                recommendations.append({
                    "survey_id": s.get("id"),
                    "target": s.get("调查对象"),
                    "location": s.get("调查地点"),
                    "findings": findings,
                    "suggested_action": "建议启动修复保护",
                })
    return recommendations


# ---- 民俗节庆档期与展演临场候补 ----
# 占用开放场次的“有效用途”：暂排申请与已确认节庆。
FESTIVAL_ACTIVE_STATUSES = ("暂排中", "已确认")
# 已办结的节庆状态：释放/空场/撤回都不再占用档期，也不再挂待补。
FESTIVAL_TERMINAL_STATUSES = ("已释放", "空场关闭", "已撤回")
EXHIBITION_WAITLIST_CONFIRMED = "已确认候补"
EXHIBITION_SLOT_CLAIMED = "已领用"
REPLY_PENDING = "暂未答复"
REPLY_ATTEND = "已答复参加"


def get_confirmed_heritage_item_profiles() -> list[dict[str, Any]]:
    """已确认的非遗项目档案，补入节庆参与项目时只接受这些档案。"""
    return [
        r for r in store.rows("heritage_item")
        if r.get("status") == "已确认" and r.get("项目名称")
    ]


def find_heritage_item_profile(project_name: str) -> dict[str, Any] | None:
    """按项目名称查找已确认项目档案；找不到即不具备补入资格。"""
    return next(
        (r for r in get_confirmed_heritage_item_profiles()
         if r.get("项目名称") == project_name),
        None,
    )


def festival_rows_for_slot(festival_name: str, time_slot: str) -> list[dict[str, Any]]:
    """同一节庆同一段时间安排下的全部节庆记录（含已办结的原暂排）。"""
    return [
        r for r in store.rows("festival")
        if r.get("节庆名称") == festival_name and r.get("时间安排") == time_slot
    ]


def find_festival_slot(festival_name: str, time_slot: str) -> dict[str, Any] | None:
    rows = festival_rows_for_slot(festival_name, time_slot)
    return rows[0] if rows else None


def active_slot_holder(
    festival_name: str, time_slot: str, exclude_id: int | None = None,
) -> dict[str, Any] | None:
    """当前占用该开放场次的有效用途（暂排中/已确认节庆）。"""
    return next(
        (r for r in festival_rows_for_slot(festival_name, time_slot)
         if r.get("id") != exclude_id and r.get("status") in FESTIVAL_ACTIVE_STATUSES),
        None,
    )


def waitlist_rows_for_slot(festival_name: str, time_slot: str) -> list[dict[str, Any]]:
    """挂在该节庆档期下的展演候补/领用记录。"""
    return [
        r for r in store.rows("exhibition")
        if r.get("关联节庆") == festival_name and r.get("举办时间") == time_slot
    ]


def confirmed_waitlists(
    festival_name: str | None = None, time_slot: str | None = None,
) -> list[dict[str, Any]]:
    """已确认的临场候补单，可按节庆与档期过滤。"""
    rows = [
        r for r in store.rows("exhibition")
        if r.get("status") == EXHIBITION_WAITLIST_CONFIRMED
    ]
    if festival_name is not None:
        rows = [r for r in rows if r.get("关联节庆") == festival_name]
    if time_slot is not None:
        rows = [r for r in rows if r.get("举办时间") == time_slot]
    return rows


def slot_reassigned_by(festival_name: str, time_slot: str) -> dict[str, Any] | None:
    """档期释放后的重新领用方：新的节庆有效用途，或已领用的展演候补单。"""
    holder = active_slot_holder(festival_name, time_slot)
    if holder is not None:
        return {"module": "festival", "entry": holder}
    claimed = next(
        (r for r in waitlist_rows_for_slot(festival_name, time_slot)
         if r.get("status") == EXHIBITION_SLOT_CLAIMED),
        None,
    )
    if claimed is not None:
        return {"module": "exhibition", "entry": claimed}
    return None


def slot_is_taken(
    festival_name: str, time_slot: str, exclude_id: int | None = None,
) -> bool:
    """档期是否已被有效用途或已领用候补单占用（唯一档期不可争用）。"""
    if active_slot_holder(festival_name, time_slot, exclude_id) is not None:
        return True
    return any(
        r.get("status") == EXHIBITION_SLOT_CLAIMED
        for r in waitlist_rows_for_slot(festival_name, time_slot)
    )


def trace_festival_slot(festival_name: str, time_slot: str) -> dict[str, Any] | None:
    """跟踪原暂排的释放结果：是否已释放、是否已被重新领用、可领用候补单。"""
    row = find_festival_slot(festival_name, time_slot)
    if row is None:
        return None
    reassigned = slot_reassigned_by(festival_name, time_slot)
    candidates = [
        r for r in confirmed_waitlists(festival_name, time_slot)
        if r.get("参演答复") == REPLY_ATTEND
    ]
    return {
        "节庆名称": festival_name,
        "时间安排": time_slot,
        "原暂排编号": row.get("关联暂排编号") or row.get("登记编号") or "",
        "原暂排状态": row.get("status"),
        "参与项目": row.get("参与项目", ""),
        "参与情况": row.get("参与情况", ""),
        "已释放": row.get("status") == "已释放",
        "释放范围说明": row.get("释放范围说明", ""),
        "已重新领用": reassigned is not None,
        "领用方模块": reassigned["module"] if reassigned else None,
        "领用记录编号": (
            reassigned["entry"].get("候补单号") or reassigned["entry"].get("登记编号")
        ) if reassigned else None,
        "可领用候补单": [
            {
                "id": r.get("id"),
                "活动名称": r.get("活动名称", ""),
                "候补单号": r.get("候补单号", ""),
                "参演答复": r.get("参演答复", ""),
            }
            for r in candidates
        ],
    }


def list_released_slots() -> list[dict[str, Any]]:
    """全部已释放档期及其临场候补跟踪信息。"""
    traces = [
        trace_festival_slot(r.get("节庆名称", ""), r.get("时间安排", ""))
        for r in store.rows("festival") if r.get("status") == "已释放"
    ]
    return [trace for trace in traces if trace is not None]