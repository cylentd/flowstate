"""Pure: pick sections by id, in the order asked. No I/O."""
from core.sections import SectionError


def select(sections, ids):
    by_id = {s.id: s for s in sections}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise SectionError(f"unknown section id(s): {', '.join(unknown)}")
    return tuple(by_id[i] for i in ids)
