from pydantic import BaseModel, ConfigDict


class ThemeOut(BaseModel):
    # from_attributes=True: build this model from an ORM object's
    # attributes (theme.id, theme.slug, ...), not just from a dict. The v1
    # name for this was `orm_mode = True`.
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    name: str
