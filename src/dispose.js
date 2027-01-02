// renderer.dispose() does not free what belongs to the model, so that is done here.
export function disposeModel(root) {
  if (!root) return;

  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();

  root.traverse(node => {
    if (node.geometry) geometries.add(node.geometry);
    for (const material of [node.material].flat()) {
      if (material) materials.add(material);
    }
    node.skeleton?.dispose();
  });

  for (const material of materials) {
    for (const value of Object.values(material)) {
      if (value?.isTexture) textures.add(value);
    }
    material.dispose();
  }

  geometries.forEach(geometry => geometry.dispose());
  textures.forEach(texture => {
    texture.dispose();
    // GLTFLoader decodes textures into ImageBitmaps, which have to be closed.
    texture.source.data?.close?.();
  });
}
