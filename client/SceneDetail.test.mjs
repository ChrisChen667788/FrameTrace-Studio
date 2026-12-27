// node --test client/SceneDetail.test.mjs (Node with TypeScript stripping)
import assert from "node:assert/strict";
import test from "node:test";
import * as T from "three";
import { SceneDetail, GeometryJobs } from "./SceneDetail.ts";

function assembly() {
  const scene = new T.Group();
  const g = new T.BoxGeometry(1, 2, 3);
  const material = new T.MeshStandardMaterial();
  scene.position.set(0.5, 4, -2);
  const items = [];
  for (let i = 0; i < 5; i++) {
    const group = new T.Group();
    group.position.set(i, 1, 2);
    group.rotation.z = Math.PI / 6;
    const mesh = new T.Mesh(g, material);
    mesh.position.x = 2;
    group.add(mesh);
    scene.add(group);
    items.push(mesh);
  }
  return { scene, g, material, items };
}

test("batch preserves nested transforms, material layers and original objects", () => {
  const { scene, g, items } = assembly();
  const other = new T.Mesh(g, new T.MeshStandardMaterial());
  scene.add(other);
  const detail = new SceneDetail(scene, true);
  assert.equal(detail.stats.triangles, 72);
  assert.equal(detail.stats.combined, 4);
  assert.equal(detail.stats.objects, 6);
  assert.equal(detail.stats.layers.length, 2);
  detail.display("auto", "all", false);
  const batch = detail.packed.children[0];
  const m = new T.Matrix4();
  items.forEach((part, i) => {
    batch.getMatrixAt(i, m);
    assert.deepEqual(m.elements, part.matrixWorld.elements.map(Math.fround));
    assert.equal(part.visible, false);
  });
  detail.display("full", other.material.uuid, true);
  assert.equal(batch.layers.mask, 0);
  assert.equal(other.layers.mask, 1);
  detail.display("source", "all", false);
  assert.equal(detail.packed.visible, false);
  for (const part of items) {
    assert.equal(part.visible, true);
    assert.equal(part.layers.mask, 1);
    assert.equal(part.geometry, g);
  }
  detail.dispose();
});

test("unsupported transforms, transparency and dynamic content stay separate", () => {
  for (const change of [
    ({ material }) => {
      material.transparent = true;
    },
    ({ items }) => {
      for (const item of items) item.scale.z = -1;
    },
    ({ items }) => {
      for (const item of items) {
        item.parent.scale.set(3, 1, 2);
        item.rotation.z = Math.PI / 4;
      }
    },
    ({ items }) => {
      for (const item of items) item.add(new T.Group());
    },
    ({ items }) => {
      for (const item of items) item.morphTargetInfluences = [0.5];
    },
    ({ items }) => {
      for (const item of items) item.receiveShadow = true;
    },
    ({ items }) => {
      for (const item of items) item.material = item.material.clone();
    },
    null,
  ]) {
    const fixture = assembly();
    change?.(fixture);
    const detail = new SceneDetail(fixture.scene, !!change);
    assert.equal(detail.stats.combined, 0);
    detail.display("auto", "all", true);
    assert.ok(fixture.items.every((mesh) => mesh.visible));
    detail.dispose();
  }
});

test("isolation does not hide child meshes, remove pre-existing layers or expose hidden parts", () => {
  const scene = new T.Group();
  const g = new T.BoxGeometry();
  const parent = new T.Mesh(g, new T.MeshStandardMaterial());
  const child = new T.Mesh(g, new T.MeshStandardMaterial());
  const hidden = child.clone();
  hidden.visible = false;
  child.layers.enable(5);
  parent.add(child, hidden);
  scene.add(parent);
  const detail = new SceneDetail(scene, true);
  assert.equal(detail.stats.objects, 2);
  detail.display("full", child.material.uuid, false);
  assert.equal(parent.visible, true);
  assert.equal(parent.layers.mask, 0);
  assert.equal(child.layers.mask, 33);
  detail.dispose();
  assert.equal(parent.layers.mask, 1);
  assert.equal(child.layers.mask, 33);
  assert.equal(hidden.visible, false);
});

test("the motion proxy may only replace full geometry during automatic motion", async () => {
  const scene = new T.Group();
  const g = new T.PlaneGeometry(1, 1, 250, 200);
  const proxy = new T.PlaneGeometry();
  const part = new T.Mesh(g, new T.MeshStandardMaterial());
  scene.add(part);
  const detail = new SceneDetail(scene, true);
  assert.equal(detail.stats.triangles, 100000);
  assert.equal(await detail.prepare({ preview: async () => proxy }), true);
  for (const [mode, moving, expected] of [
    ["auto", true, proxy],
    ["full", true, g],
    ["auto", true, proxy],
    ["auto", false, g],
    ["auto", true, proxy],
    ["source", true, g],
    ["auto", true, proxy],
  ]) {
    detail.display(mode, "all", moving);
    assert.equal(part.geometry, expected);
  }
  detail.dispose();
  assert.equal(part.geometry, g);
});

test("reject oversized, invalid or unsupported compressed streams before worker allocation", () => {
  const jobs = new GeometryJobs();
  let decoder;
  jobs.install({
    setMeshoptDecoder(d) {
      decoder = d;
    },
  });
  for (const [count, size, mode] of [
    [1, 0, "ATTRIBUTES"],
    [1, 256, "TRIANGLES"],
    [1, 4, "UNKNOWN"],
    [1000000000, 4, "INDICES"],
  ])
    assert.throws(() =>
      decoder.decodeGltfBufferAsync(
        count,
        size,
        new Uint8Array(),
        mode,
        "NONE",
      ),
    );
  jobs.close();
});
