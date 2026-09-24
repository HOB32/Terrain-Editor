# Skin Studio guide

Open Skin Maker in the Dev Hub. The workspace combines a 3D view, UV editor,
material layers and the existing native pack builder. This is an independent,
Forgelight-inspired editor, not Sony/Daybreak's original engine tools.

## Create a skin

1. Browse the Skin Library and choose **Edit this skin**, or open a saved draft.
2. Select a **Material**, then **Start layers**. Its colour map loads at native
   resolution (up to 4096 pixels per side). Existing part paint stays separately editable and is preserved when
   starting layers; your original texture and paint corrections remain intact.
3. Add **Colour** or **Image** layers. Choose Normal, Multiply, Overlay, Screen,
   Darken or Lighten, set opacity, reorder, duplicate or hide layers.
4. Click a part in 3D, or draw a mask on the UV canvas. **Find all parts** derives
   selectable pieces from mesh/UV connectivity. **Use selection** applies the
   area to the selected layer. Each material has its own layer stack.
5. **Save** keeps the layer documents. **Build pack** bakes per-material DDS maps
   and binds them to private native assets and the existing item/model tables.
   Your local gameplay server still needs the generated registration data.

Layer blending runs in a browser worker. The game build uses the same blend
math on the server; PNG exports and native DDS exports share that composition.
DDS compression can introduce small differences from the lossless PNG.

## Reach every surface

Use **3D + UV**, **UV**, or **3D**; six camera directions and **Fit** are available.
**Isolate material** hides other meshes. The UV map exposes surfaces hidden by
other geometry. Shared/overlapping UVs share pixels: independent finishes on
those surfaces require changing the UV layout in a modelling application.

- Pen: click anchors; drag from a new anchor to create curve handles.
- Enter or **Close path** closes the selection. Escape cancels the open path.
- Backspace removes its last anchor; arrows move it (Shift = ten pixels).
- Brush/eraser paint the selection mask. **Use selection** commits it to a layer.
- Wheel zooms; Space-drag pans the UV canvas. Arrows pan when no anchor is active.
- On the 3D canvas, arrows rotate, + / - zoom, and Home resets the camera.
- Ctrl+Z / Ctrl+Shift+Z undo/redo layer changes; Ctrl+S saves outside text fields.

History keeps 16 layer operations per material during the current editing
session. Saved masks are raster PNGs; closed pen curves are not editable vector
objects. Saved layers stay editable after reopening. Keyboard focus indicators,
labelled controls, live status, responsive panels, custom scrollbars and reduced
motion support are included; this is not a claim of a full WCAG audit.

## Edit externally and extract sources

**Colour PNG**, **UV guide**, and **Layers file** export the active material.
**Import layers file** restores a document for the same material. **Image
placement** scales, rotates and offsets imported artwork without replacing its
stored source image. PNG/JPG/WebP and supported DDS formats can be imported.

**Extract skin source** includes original DDS mip chains, native model/rig bytes,
all referenced LOD/material files, appearance parameters, table rows, source
hashes, assembled editable colour maps, UV0/UV1 guides, layer documents and custom
OBJ sources. Missing dependencies and any fallback files are reported. Native
colour bakes cover recovered base-tint, tiling and decal math. Pattern/wear
shaders, lighting and reflections are not a lossless texture bake. Decals whose
supplied placement misses the model are explicitly reported; appearance records
must still be checked against the corresponding game build.

## Introduce a custom weapon model

1. Choose the existing weapon/view whose rig should drive the new model.
2. Under **Custom weapon model**, export the donor OBJ as an alignment reference.
3. Model in Blender or another modeller. Use metres, Y up; preserve the grip,
   magazine, bolt and other moving-part alignment. Triangulate and unwrap the
   result, then export one material as OBJ.
4. **Inspect new OBJ** validates it, transfers donor weights from nearest vertices,
   rebuilds tangents and shows the geometry on its new UVs. The report records
   transfer distances and whether the rig bytes were preserved.
5. Save and build. The selected view gets the private replacement DME across its
   LODs. Import other views separately. Materials use your layer textures.

Current mesh limits: one donor mesh, one draw, supported native vertex layout,
65,535 split vertices, 200,000 triangles, an 8 MiB OBJ, and a maximum permitted
transfer distance of 0.5 metres. Unsupported layouts and bad scale/UVs fail with
an explanation. Source hashes are checked again at build time.

The original skeleton, attachments and animation references remain. This is
nearest-vertex weight transfer, not animation authoring or guaranteed automatic
rigging. Inspect moving-part weights, grip, reload, muzzle placement, bounds and
material/normal-map compatibility in game. Other views require their own imports;
new collision shapes, skeletons, animations and GLB/FBX rig imports are not
implemented by this importer. The OBJ/GLB source exports remain bind-pose assets.

## Resize the workspace

Drag the dividers beside the editing and layers panels, below My saved skins,
and between the 3D and UV views. Focus a divider and use arrow keys for keyboard
resizing (Shift makes larger steps). Home or double-click resets that divider;
**Reset workspace** restores all sizes. Layout preferences are remembered locally.

## Place artwork directly on a model

Drop a transparent PNG onto the desired surface in 3D, or choose **Place PNG on
model**, select an image, then click the model. The selected surface determines
the material. Placement creates an editable decal layer above existing part
colour corrections, preserving those corrections underneath.

Select the decal layer to change its blend mode and opacity. Use **Move decal on
model** to drag it, or set position, size, angle and colour in its inspector.
**Protect raised details** limits projection to the anchor surface; depth checks
avoid painting through to rear geometry. Placement uses the camera view captured
when the decal was created. Rotate the model before placing artwork on another
side. Shared or mirrored UVs share the resulting pixels; independent artwork on
those surfaces requires a different UV layout.

The original image and placement are saved, allowing later transformations.
Painting into a decal rasterizes it and ends its transform editing. Undo/redo,
PNG export and native DDS export use the same composition. Ordinary texture
layers sit below part corrections; decal layers sit above them.

## Animation flow

**Same flow (preview)** restores shared object-space flow across the model in
the editor and saves the preference. Native game animation export still follows
the model's original UVs; the preview checkbox does not change that game shader.
