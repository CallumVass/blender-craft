"""Action helpers shared by look.py, inspect.py and export.py (Blender 5 slotted actions).

Blender 5 keeps F-curves in action.layers[].strips[].channelbags[], one channelbag per slot, and an ID
animated by an action also needs the right slot. These helpers hide that.
"""

import bpy

# the two-letter prefix of a slot identifier ("OBCube") -> bpy.data collection holding that kind of ID
ID_COLLECTIONS = {"OB": "objects", "KE": "shape_keys", "CA": "cameras", "LA": "lights", "MA": "materials",
                  "WO": "worlds", "ME": "meshes", "CU": "curves", "AR": "armatures"}


def fcurves_of(action):
    """Every F-curve of an action, across all slots."""
    out = []
    for layer in action.layers:
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                out.extend(cb.fcurves)
    return out


def animatable_ids(skip=lambda ob: False):
    """Objects and shape-key blocks: what the actions we deal with can animate."""
    return [ob for ob in bpy.data.objects if not skip(ob)] + list(bpy.data.shape_keys)


def action_targets(action, skip=lambda ob: False):
    """[(id, slot)] that this action animates: its current users, else the ID a slot is named after,
    else (for bone-path actions) any armature that has those bones, else any object with animation data."""
    found = []
    for idb in animatable_ids(skip):
        ad = idb.animation_data
        if ad and ad.action == action:
            found.append((idb, ad.action_slot))
    if found:
        return found
    for slot in action.slots:
        coll = ID_COLLECTIONS.get(slot.identifier[:2])
        idb = getattr(bpy.data, coll).get(slot.identifier[2:]) if coll else None
        if idb is not None:
            found.append((idb, slot))
    if found:
        return found
    bones = {fc.data_path.split('"')[1] for fc in fcurves_of(action) if fc.data_path.startswith("pose.bones[")}
    slot = action.slots[0] if len(action.slots) else None
    if bones:
        return [(ob, slot) for ob in bpy.data.objects
                if ob.type == "ARMATURE" and bones <= {b.name for b in ob.pose.bones}]
    return [(ob, slot) for ob in bpy.data.objects if ob.animation_data and not skip(ob)]


class ActionPreview:
    """Assign an action (with the right slot) to its owners, NLA off, and put everything back afterwards."""

    def __init__(self, action, skip=lambda ob: False):
        self.action = action
        self.targets = action_targets(action, skip)
        self.saved = []

    def __enter__(self):
        for idb, slot in self.targets:
            ad = idb.animation_data or idb.animation_data_create()
            self.saved.append((idb, ad.action, ad.action_slot, ad.use_nla))
            ad.use_nla = False  # an NLA stack would be added on top of the action being previewed
            ad.action = self.action
            if slot is not None:
                try:
                    ad.action_slot = slot
                except (TypeError, RuntimeError):
                    pass
        bpy.context.view_layer.update()
        return self

    def __exit__(self, *exc):
        for idb, act, slot, nla in self.saved:
            ad = idb.animation_data
            ad.action = act
            if act is not None and slot is not None:
                ad.action_slot = slot
            ad.use_nla = nla
        bpy.context.view_layer.update()
