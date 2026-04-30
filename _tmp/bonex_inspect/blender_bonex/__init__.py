import bpy
from .panel import classes, BoneXSettings, handler


bl_info = {
    "name": "BoneX",
    "author": "oimoyu",
    "version": (1, 2, 3),
    "blender": (3, 6, 1),
    "location": "View3D > Sidebar > BoneX",
    "description": "Author page: https://blendermarket.com/creators/oimoyu",
    "category": "Object",
}

# TODO：考虑自动勾选inherit_rotation
# TODO: 软连接存到骨架里面

def register():
    # delete when release
    bpy.app.debug = False

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.bonex_settings = bpy.props.PointerProperty(type=BoneXSettings)

    handler.register_handlers()


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.bonex_settings

    handler.unregister_handlers()


# if __name__ == "__main__":
#     register()
