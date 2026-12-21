"""SubQ Blender Studio - turn a text brief into a rendered 3D scene.

Pipeline: brief -> SubQ Savant (max reasoning effort) writes a Blender Python
script -> Blender runs headless, saves .blend, exports .glb and renders a still
-> Savant looks at the render, critiques it and rewrites the scene -> repeat.
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
