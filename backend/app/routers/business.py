"""跨模块业务接口：提供模块间关联查询和工作流数据。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.business import (
    aggregate_annual_data,
    calculate_funding_priority,
    count_master_trainings,
    get_endangerment_level,
    get_inheritor_names,
    get_heritage_item_names,
    get_restoration_recommendations,
    get_training_quota,
    get_workshop_names,
    get_document_titles,
    list_released_slots,
    trace_festival_slot,
)

router = APIRouter(prefix="/api/business", tags=["跨模块业务"])


@router.get("/heritage-items")
def list_heritage_items() -> list[str]:
    """已确认的非遗项目名称列表，供传承人、技艺实录等模块引用。"""
    return get_heritage_item_names()


@router.get("/inheritors")
def list_inheritors() -> list[str]:
    """已确认的传承人姓名列表，供授徒、展演等模块引用。"""
    return get_inheritor_names()


@router.get("/workshops")
def list_workshops() -> list[str]:
    """已确认传习所名称列表。"""
    return get_workshop_names()


@router.get("/document-titles")
def list_document_titles() -> list[str]:
    """已确认文献档案标题列表。"""
    return get_document_titles()


@router.get("/funding-priority")
def funding_priority(project: str) -> dict:
    """根据项目名称查询拨款优先级和建议金额。"""
    return calculate_funding_priority(project)


@router.get("/endanger-level")
def endanger_level(project: str) -> dict:
    """查询项目的濒危等级。"""
    level = get_endangerment_level(project)
    return {"project": project, "endanger_level": level or "未评估"}


@router.get("/training-quota")
def training_quota(master: str) -> dict:
    """查询传承人的授徒名额上限和已用名额。"""
    quota = get_training_quota(master)
    used = count_master_trainings(master)
    return {"master": master, "quota": quota, "used": used, "remaining": max(0, quota - used)}


@router.get("/restoration-recommendations")
def restoration_recommendations() -> list[dict]:
    """从田野调查中提取的修复建议列表。"""
    return get_restoration_recommendations()


@router.get("/aggregate/{year}")
def aggregate_report(year: str) -> dict:
    """聚合所有模块数据，用于生成年度报告。"""
    return aggregate_annual_data(year)


@router.get("/festival-slot")
def festival_slot(festival: str, time: str) -> dict:
    """跟踪原暂排的释放结果：是否已释放、是否已重新领用、可领用候补单。"""
    trace = trace_festival_slot(festival, time)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"未找到节庆「{festival}」在{time}的档期记录")
    return trace


@router.get("/released-slots")
def released_slots() -> list[dict]:
    """已释放档期清单：后续分配须核对临场候补单与保护单位确切参演答复。"""
    return list_released_slots()