from django.db import models
from django.utils.text import slugify


def unique_slug(model, source: str, max_length: int, exclude_pk=None, fallback: str = "item") -> str:
    """A slug for ``source`` that no other ``model`` row uses yet.

    Names that slugify to nothing (emoji, CJK) fall back to ``fallback``;
    clashes get -2, -3, ... so saving never hits the unique constraint.
    """
    base = slugify(source or "")[:max_length].strip("-") or fallback
    qs = model._default_manager.all()
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    candidate, n = base, 2
    while qs.filter(slug=candidate).exists():
        suffix = f"-{n}"
        candidate = f"{base[: max_length - len(suffix)].rstrip('-')}{suffix}"
        n += 1
    return candidate


class TimeStampedModel(models.Model):
    """Abstract base providing created/updated timestamps on every row."""

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
