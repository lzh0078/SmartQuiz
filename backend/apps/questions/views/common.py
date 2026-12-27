"""视图公共辅助：日期/整数/分页/数组参数解析（6.9.63 自 views.py 拆出）。"""

from datetime import date as date_type

from rest_framework.exceptions import ValidationError


def _parse_date(value):
    """解析 'YYYY-MM-DD'；非法值抛 DRF ValidationError。"""
    if not value:
        return None
    try:
        return date_type.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValidationError({"date": "日期格式应为 YYYY-MM-DD"})


def _positive_int_param(params, key, default, max_value=None):
    raw = params.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({key: "必须为正整数"})
    if value < 1:
        raise ValidationError({key: "必须为正整数"})
    if max_value is not None and value > max_value:
        raise ValidationError({key: "不能超过 %d" % max_value})
    return value


def _paginate_queryset(request, queryset, serializer_class, default_page_size=20):
    page = _positive_int_param(request.query_params, "page", 1)
    page_size = _positive_int_param(
        request.query_params, "page_size", default_page_size, max_value=100
    )
    count = queryset.count()
    start = (page - 1) * page_size
    items = list(queryset[start:start + page_size])
    data = serializer_class(items, many=True).data
    total_pages = (count + page_size - 1) // page_size if count else 0
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "results": data,
    }


def _parse_int_list(value, field, max_items=None):
    """把请求体里的 ID/枚举数组校验成 int 列表（去重保序）。"""
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValidationError({field: "必须为数组"})
    out = []
    for raw in value:
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            raise ValidationError({field: "元素必须为整数"})
        try:
            num = int(raw)
        except (TypeError, ValueError):
            raise ValidationError({field: "元素必须为整数"})
        if num < 1:
            raise ValidationError({field: "元素必须为正整数"})
        if num not in out:
            out.append(num)
    if max_items is not None and len(out) > max_items:
        raise ValidationError({field: "最多选择 %d 项" % max_items})
    return out


def _parse_choice_list(value, field, allowed):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValidationError({field: "必须为数组"})
    out = []
    for raw in value:
        if raw not in allowed:
            raise ValidationError({field: "包含不支持的取值：%s" % raw})
        if raw not in out:
            out.append(raw)
    return out


def _optional_int(value, field):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValidationError({field: "必须为正整数"})
    try:
        num = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "必须为正整数"})
    if num < 1:
        raise ValidationError({field: "必须为正整数"})
    return num


def _bounded_int_param(params, key, default, minimum, maximum):
    """读取并校验整数查询参数；缺省返回 default，越界/非法一律 400。"""
    raw = params.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({key: "必须为整数"})
    if value < minimum or value > maximum:
        raise ValidationError({key: "须在 %d-%d 之间" % (minimum, maximum)})
    return value
