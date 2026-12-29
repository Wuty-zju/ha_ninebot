"""Resolve a bounded follow-up about the rides in the current comparison."""

import re
from typing import Any
from unicodedata import normalize

from .compat import validation as vol

RIDE_QUESTION_HINT = (
    "This follow-up is unclear or unsupported. Ask about distance, energy, "
    "overlapping ride times, time and energy together, the rides with recorded energy, "
    "or exclude one ride by number (for example, 'without the second ride'). "
    "暂时无法判断这条追问。可以问总里程、哪些行程兼顾用时和能耗、只看有耗电记录的行程，"
    "或按序号排除一趟（例如“去掉第二趟呢”）。"
)
EN_POSITIONS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "1st": 1,
    "2nd": 2,
    "3rd": 3,
    "4th": 4,
    "5th": 5,
}


def departure_changes(question: str) -> dict[str, Any]:
    """Interpret a whole reply about one condition. Never infer a vehicle or multiply a trip."""
    text = " ".join(normalize("NFKC", question).casefold().split()).rstrip("?.!。 ")
    if text in {"check again", "recheck", "再查一次", "再检查一次", "现在呢"}:
        return {}
    zh = r"(?:那么? ?)?(?:如果 ?)?"
    km = r"([0-9]{1,4}(?:\.[0-9]{1,6})?)"
    percent = r"([0-9]{1,3})\s*%"
    if match := re.fullmatch(
        rf"{zh}(?:只 ?)?(?:预留|留) ?(?:(?:改成|改为|调到) ?)?{km} ?(?:公里|千米|km)(?: ?[呢吧])?",
        text,
    ) or re.fullmatch(
        rf"(?:(?:what if (?:i|we) |only )?(?:reserve|leave|keep) |"
        rf"(?:change |set )?(?:the )?reserve to ){km} km(?: in reserve)?",
        text,
    ):
        return {"reserve_km": float(match[1])}
    if match := re.fullmatch(
        rf"{zh}(?:主电池|电池|电量|最低电量|目标电量) ?"
        rf"(?:(?:改为|改成|调到|至少|要) ?)?{percent}(?: ?[呢吧])?",
        text,
    ) or re.fullmatch(
        rf"(?:(?:change |set )?(?:the )?(?:minimum |target )?(?:battery|charge)"
        rf"(?: level)?(?: to)? |at least ){percent}(?: battery)?",
        text,
    ):
        return {"target_percent": int(match[1])}
    raise vol.Invalid("Specify a reserve in km or a minimum battery percentage")


EN_EXCLUDE = re.compile(
    r"(?:please )?(?:(?P<distance>what(?:'s| is| was) (?:the )?total distance (?=without ))"
    r"|(?:what|how) about |what if (?:we |i )?)?"
    r"(?:remove|exclude|omit|drop|skip|leave out|take out|without|ignore) (?:the )?"
    rf"(?:(?P<ordinal>{'|'.join(EN_POSITIONS)}|[1-5]) (?:ride|trip)"
    r"|(?:ride|trip) (?P<digit>[1-5]))"
    r"(?: from (?:this|the) comparison| and (?:recalculate|compare again))?(?: please)?"
)
ZH_EXCLUDE = re.compile(
    r"(?:那么?|请|如果)?(?:去掉|排除|剔除|移除|不算|不用|不计|不含|跳过)"
    r"第?([一二两三四五1-5])(?:趟|次|个行程)(?:以后|之后|后)?"
    r"(?:(?P<distance>,?(?:还剩多少公里|(?:剩下的)?总里程(?:是?多少(?:公里)?)?))"
    r"|再算|再比较)?(?:了|呢|吧|吗)?"
)
ZH_POSITIONS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5}

EN_ENERGY = (
    r"(?:energy(?: use| usage| consumption| intensity)?|wh(?:/km)?|"
    r"(?:energy|wh) per (?:km|kilomet(?:er|re)))"
)
EN_METRIC = rf"(?:(?:combined|total|weighted|average) )?{EN_ENERGY}"
EN_RIDES = r"(?:rides|trips)"
EN_QUESTION = re.compile(
    rf"(?:please )?(?:"
    rf"(?:(?:compare|show|calculate|how does) )?(?:the |overall )?{EN_METRIC}"
    rf"(?: (?:for|of|across) (?:these|the selected|all) {EN_RIDES})?(?: compare)?"
    rf"|(?:what about|what is|what was|what's) (?:the )?{EN_METRIC}"
    rf"(?: (?:for|of|across) (?:these|the selected|all) {EN_RIDES})?"
    rf"|compare (?:these|the selected|all(?: the)?) {EN_RIDES}"
    rf"|how much energy (?:did|do) (?:these|the selected|all(?: the)?) {EN_RIDES} use"
    rf"|which (?:ride|trip) (?:used the least energy|(?:was|is) (?:the )?most efficient)"
    rf"|which (?:of these |of the selected )?{EN_RIDES} (?:was|were|is|are) "
    rf"(?:both )?(?:quick|fast) and (?:energy[- ]?)?efficient"
    rf"|(?:(?:only )?(?:look at|compare|use|show|count|include) |what about )?"
    rf"(?:only )?(?:the )?{EN_RIDES} with (?:known|recorded|measured|available) "
    rf"energy(?: use| usage| data| consumption)?(?: only)?"
    rf")"
)

ZH_ENERGY = (
    r"(?:总)?(?:耗电量?|用电量?|能耗|电耗)|平均(?:能耗|电耗)|"
    r"(?:平均)?每公里(?:的)?(?:耗电量?|能耗|电耗)|wh(?:/km)?"
)
ZH_QUESTION = re.compile(
    rf"(?:那么?|请)?(?:"
    rf"(?:看(?:看|一下)?|比较|对比|算(?:一下)?)?(?:这些|这几趟|这组|全部|所选)?"
    rf"(?:行程|骑行)?的?(?:{ZH_ENERGY})(?:是?多少|怎么[样比]|如何)?"
    rf"|(?:比较|对比)(?:这些行程|这些骑行|这几趟|所选行程)"
    rf"|哪(?:一)?(?:趟|次|个行程)(?:最省电|(?:耗电量?|能耗|电耗)(?:最低|最少))"
    rf"|(?:这几趟里|所选行程中)?(?:哪些|哪几趟)(?:行程)?"
    rf"(?:兼顾用时(?:和|与)(?:平均)?能耗|既(?:快|省时)又省电)"
    rf"|只(?:看(?:一下)?|比较|对比|算|统计|计入)(?:一下)?(?:有|已有|已知|记录了)"
    rf"(?:耗电量?|用电量?|能耗|电耗)(?:数据|记录)?(?:的?(?:行程|骑行|几趟)|的)?"
    rf")(?:呢|吧|吗)?"
)


def ride_question_arguments(selection_ref: str, question: str) -> dict[str, Any]:
    """Resolve one explicit change, or accept a comparison within the same scope."""
    text = " ".join(normalize("NFKC", question).casefold().split()).rstrip("?.!。 ")
    compact = text.replace(" ", "")
    if re.fullmatch(
        r"(?:(?:what(?:'s| is| was) |show )?(?:the )?(?:combined|total) distance"
        r"(?: (?:for|of|across) (?:these|the selected) (?:rides|trips))?|"
        r"how far did (?:i|we) (?:go|ride|travel) (?:in total|altogether|"
        r"(?:on|across) (?:these|the selected) (?:rides|trips)))",
        text,
    ):
        return {"selection_ref": selection_ref, "metric": "distance_km", "language": "en"}
    if re.fullmatch(
        r"(?:那么?|请)?(?:这几趟(?:行程)?|这些行程|所选行程)?(?:一共|合计|总共)?"
        r"(?:总?(?:里程|距离)(?:是?多少(?:公里)?)?|骑了?(?:多远|多少公里)|多少公里)(?:呢)?",
        compact,
    ):
        return {"selection_ref": selection_ref, "metric": "distance_km", "language": "zh-Hans"}
    if re.fullmatch(
        r"(?:did (?:these|the|our)(?: two)? (?:rides|trips) overlap(?: in time)?|"
        r"how (?:long|much) did (?:these|the|our)(?: two)? (?:rides|trips) overlap|"
        r"which (?:rides|trips) overlapped(?: in time)?)",
        text,
    ):
        return {"selection_ref": selection_ref, "include_clock_overlap": True, "language": "en"}
    if re.fullmatch(
        r"(?:这[几两三四五]趟(?:行程)?|所选行程|两辆车的行程|哪些行程)"
        r"(?:时间|时段)?(?:有(?:没有)?|是否)?(?:重合|重叠)(?:了)?(?:多久|多长时间|吗|呢)?",
        compact,
    ):
        return {
            "selection_ref": selection_ref,
            "include_clock_overlap": True,
            "language": "zh-Hans",
        }
    if match := EN_EXCLUDE.fullmatch(text):
        ordinal = match["ordinal"] or match["digit"]
        position = int(ordinal) if ordinal.isdigit() else EN_POSITIONS[ordinal]
        language = "en"
    elif match := ZH_EXCLUDE.fullmatch(compact):
        ordinal = match[1]
        position = int(ordinal) if ordinal.isdigit() else ZH_POSITIONS[ordinal]
        language = "zh-Hans"
    elif EN_QUESTION.fullmatch(text) or ZH_QUESTION.fullmatch(compact):
        return {"selection_ref": selection_ref}
    else:
        raise vol.Invalid(RIDE_QUESTION_HINT)
    result = {"selection_ref": selection_ref, "exclude_position": position}
    if match["distance"]:
        result.update(metric="distance_km", language=language)
    return result
