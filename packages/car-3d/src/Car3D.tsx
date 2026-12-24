"use client";

import { ContactShadows, Environment, Lightformer, OrbitControls, useGLTF } from "@react-three/drei";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import {
  forwardRef,
  Suspense,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  type ComponentRef,
  type JSX,
  type MutableRefObject,
  type ReactNode,
} from "react";
import { Box3, CanvasTexture, Mesh, PerspectiveCamera, SRGBColorSpace, Vector3, type Material } from "three";
import { poseFor } from "./cameras";
import { buildHighlightUniforms } from "./highlight";
import { applyPaint } from "./paint";
import type { CameraView, PanelKey } from "./panels";
import { createRegionUniforms, patchRegionHighlight, setRegionUniforms } from "./regionShader";
import { panelAt, type Regions, type Vec3 } from "./regions";

export type Car3DHandle = { snapshot(view: CameraView): Promise<string> }; // data URL PNG 1200×900

export type Car3DProps = {
  modelUrl: string;
  regions: Regions;
  color: string; // hex da lataria
  highlights?: { panel: PanelKey; color: string }[];
  pins?: { number: number; point: Vec3; color: string }[];
  view?: CameraView; // anima a câmera até a vista
  autoRotate?: boolean;
  showRegions?: boolean; // wireframe das caixas (calibração)
  onPanelTap?: (panel: PanelKey | null, point: Vec3) => void;
  className?: string;
  /** Extras dentro da cena (ex.: TransformControls da tela de calibração). */
  children?: ReactNode;
};

const SNAPSHOT_W = 1200;
const SNAPSHOT_H = 900;
const TAP_SLOP_PX = 6;
/** Proporção do quadro a partir da qual as poses de cameras.ts enquadram o carro inteiro. */
const WIDE_ASPECT = 1.1;

type Controls = ComponentRef<typeof OrbitControls>;
type SnapshotFn = (view: CameraView) => Promise<string>;

/** Piso do estúdio: só a sombra do carro (disco e aro saíam cortados pelo quadro). */
function Platform({ bbox }: { bbox: Box3 }): JSX.Element {
  const center = bbox.getCenter(new Vector3());
  const size = bbox.getSize(new Vector3());
  const r = Math.max(size.x, size.z) * 0.62;
  // frames=1: a sombra é calculada uma vez por modelo, não a cada quadro
  return (
    <ContactShadows
      position={[center.x, bbox.min.y + 0.001 * r, center.z]}
      scale={r * 2}
      far={size.y}
      blur={2.4}
      opacity={0.8}
      resolution={512}
      frames={1}
    />
  );
}

/** Reflexos de estúdio gerados na hora (nada baixado): dão brilho à pintura e aos vidros. */
function Studio(): JSX.Element {
  return (
    <Environment resolution={256} frames={1}>
      <color attach="background" args={["#0c0c0e"]} />
      <Lightformer form="rect" intensity={3} position={[0, 6, 0]} rotation-x={Math.PI / 2} scale={[9, 5, 1]} />
      <Lightformer form="rect" intensity={1.6} position={[7, 2.5, 2]} rotation-y={-Math.PI / 2} scale={[9, 2.5, 1]} />
      <Lightformer form="rect" intensity={1.6} position={[-7, 2.5, -2]} rotation-y={Math.PI / 2} scale={[9, 2.5, 1]} />
      <Lightformer form="rect" intensity={1.2} position={[0, 2, 8]} rotation-y={Math.PI} scale={[6, 2, 1]} />
      <Lightformer form="rect" intensity={0.8} position={[0, 2, -8]} scale={[6, 2, 1]} />
    </Environment>
  );
}

/** Marcador numerado desenhado num canvas 2D: entra no snapshot (um <Html> não entraria). */
function Pin({ number, color, position, scale }: { number: number; color: string; position: Vec3; scale: number }): JSX.Element {
  const texture = useMemo(() => {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const ctx = c.getContext("2d");
    if (ctx) {
      ctx.beginPath();
      ctx.arc(64, 64, 56, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = 8;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
      ctx.fillStyle = "#111111";
      ctx.font = "bold 64px sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(number), 64, 68);
    }
    const t = new CanvasTexture(c);
    t.colorSpace = SRGBColorSpace;
    return t;
  }, [number, color]);
  useEffect(() => () => texture.dispose(), [texture]);
  return (
    <sprite position={position} scale={scale} renderOrder={10}>
      <spriteMaterial map={texture} depthWrite={false} />
    </sprite>
  );
}

function RegionBoxes({ regions }: { regions: Regions }): JSX.Element {
  return (
    <>
      {Object.entries(regions.panels).flatMap(([key, boxes]) =>
        (boxes ?? []).map((box, i) => (
          <mesh key={`${key}-${i}`} position={box.center} rotation-y={box.rotationY ?? 0}>
            <boxGeometry args={box.size} />
            <meshBasicMaterial color="#00e5ff" wireframe />
          </mesh>
        )),
      )}
    </>
  );
}

type SceneProps = Omit<Car3DProps, "className" | "children"> & { snapRef: MutableRefObject<SnapshotFn | null> };

function Scene({
  modelUrl,
  regions,
  color,
  highlights,
  pins,
  view,
  autoRotate,
  showRegions,
  onPanelTap,
  snapRef,
}: SceneProps): JSX.Element {
  const gltf = useGLTF(modelUrl);
  const { gl, camera, scene: root, size } = useThree();
  const controls = useRef<Controls>(null);
  const goal = useRef<{ position: Vector3; target: Vector3 } | null>(null);
  const down = useRef<{ x: number; y: number; point: Vec3 } | null>(null);

  // cópia própria: o cache do useGLTF é compartilhado entre instâncias
  const model = useMemo(() => gltf.scene.clone(true), [gltf.scene]);
  const bbox = useMemo(() => new Box3().setFromObject(model), [model]);
  const uniforms = useMemo(() => createRegionUniforms(), []);

  // vidro, roda, farol, para-choque: todo material ganha o destaque, não só a lataria (clones: o cache do
  // useGLTF é compartilhado). Antes da pintura, que clona a partir destes.
  const patched = useMemo(() => {
    const clones = new Map<Material, Material>();
    const swap = (m: Material): Material => {
      let c = clones.get(m);
      if (!c) {
        c = m.clone();
        patchRegionHighlight(c, uniforms);
        clones.set(m, c);
      }
      return c;
    };
    model.traverse((obj) => {
      if (obj instanceof Mesh) obj.material = Array.isArray(obj.material) ? obj.material.map(swap) : swap(obj.material);
    });
    return [...clones.values()];
  }, [model, uniforms]);
  useEffect(() => () => patched.forEach((m) => m.dispose()), [patched]);

  // chave em string: um `regions` recriado a cada render não reclona os materiais
  const paintKey = regions.paintMaterials.join("\n");
  const painted = useMemo(() => {
    const mats = applyPaint(model, paintKey ? paintKey.split("\n") : [], color);
    for (const m of mats) patchRegionHighlight(m, uniforms);
    return mats;
  }, [model, patched, paintKey, color, uniforms]);
  useEffect(() => () => painted.forEach((m) => m.dispose()), [painted]);

  useEffect(() => {
    setRegionUniforms(uniforms, buildHighlightUniforms(highlights ?? [], regions));
  }, [uniforms, highlights, regions]);

  // as poses foram feitas para um quadro largo: em quadro estreito (celular em pé, coluna do tablet) a câmera
  // recua na proporção, senão o carro sai cortado. Em ref: redimensionar não refaz a pose.
  const aspect = useRef(1);
  aspect.current = size.width / Math.max(size.height, 1);

  // primeira pose sem animação; depois, cada troca de `view` anima até a nova vista
  const placed = useRef(false);
  useEffect(() => {
    const target = view && view !== "free" ? view : placed.current ? null : "front34";
    if (!target) return;
    const pose = poseFor(target, bbox);
    const next = { position: new Vector3(...pose.position), target: new Vector3(...pose.target) };
    next.position.sub(next.target).multiplyScalar(Math.max(1, WIDE_ASPECT / aspect.current)).add(next.target);
    if (placed.current) {
      goal.current = next;
    } else {
      camera.position.copy(next.position);
      controls.current?.target.copy(next.target);
      camera.lookAt(next.target);
      controls.current?.update();
      placed.current = true;
    }
  }, [view, bbox, camera]);

  useFrame((_, delta) => {
    const g = goal.current;
    const c = controls.current;
    if (!g || !c) return;
    const k = 1 - Math.exp(-delta * 6);
    camera.position.lerp(g.position, k);
    c.target.lerp(g.target, k);
    c.update();
    if (camera.position.distanceTo(g.position) < 1e-3 * bbox.getSize(new Vector3()).length()) goal.current = null;
  });

  useEffect(() => {
    snapRef.current = async (snapView) => {
      if (!(camera instanceof PerspectiveCamera)) throw new Error("car-3d: snapshot exige câmera perspectiva");
      const saved = { position: camera.position.clone(), aspect: camera.aspect, ratio: gl.getPixelRatio() };
      const savedTarget = controls.current?.target.clone();
      try {
        if (snapView !== "free") {
          const pose = poseFor(snapView, bbox);
          camera.position.set(...pose.position);
          camera.lookAt(...pose.target);
        }
        camera.aspect = SNAPSHOT_W / SNAPSHOT_H;
        camera.updateProjectionMatrix();
        gl.setPixelRatio(1);
        gl.setSize(SNAPSHOT_W, SNAPSHOT_H, false);
        gl.render(root, camera);
        return gl.domElement.toDataURL("image/png");
      } finally {
        camera.position.copy(saved.position);
        camera.aspect = saved.aspect;
        camera.updateProjectionMatrix();
        if (savedTarget) camera.lookAt(savedTarget);
        gl.setPixelRatio(saved.ratio);
        gl.setSize(size.width, size.height, false);
      }
    };
    return () => {
      snapRef.current = null;
    };
  }, [snapRef, camera, gl, root, size, bbox]);

  const toModel = (e: ThreeEvent<PointerEvent>): Vec3 => {
    const p = model.worldToLocal(e.point.clone());
    return [p.x, p.y, p.z];
  };
  const handleDown = (e: ThreeEvent<PointerEvent>): void => {
    e.stopPropagation();
    down.current = { x: e.nativeEvent.clientX, y: e.nativeEvent.clientY, point: toModel(e) };
  };
  const handleUp = (e: ThreeEvent<PointerEvent>): void => {
    e.stopPropagation();
    const d = down.current;
    down.current = null;
    // arrastar (girar a câmera) não conta como toque
    if (!d || Math.hypot(e.nativeEvent.clientX - d.x, e.nativeEvent.clientY - d.y) > TAP_SLOP_PX) return;
    onPanelTap?.(panelAt(d.point, regions), d.point);
  };

  const bboxCenter = bbox.getCenter(new Vector3());
  const pinSize = bbox.getSize(new Vector3()).length() * 0.012;
  return (
    <>
      <primitive object={model} onPointerDown={handleDown} onPointerUp={handleUp} />
      <Platform key={modelUrl} bbox={bbox} />
      {showRegions && <RegionBoxes regions={regions} />}
      {(pins ?? []).map((pin) => {
        // empurra o marcador para fora da lataria, a partir do centro do carro
        const p = new Vector3(...pin.point).sub(bboxCenter).setLength(pinSize).add(new Vector3(...pin.point));
        return <Pin key={pin.number} number={pin.number} color={pin.color} position={[p.x, p.y, p.z]} scale={pinSize * 4} />;
      })}
      <OrbitControls
        ref={controls}
        makeDefault
        enablePan={false}
        autoRotate={autoRotate}
        autoRotateSpeed={1.2}
        onStart={() => {
          goal.current = null; // o usuário pegou a câmera: para a animação
        }}
      />
    </>
  );
}

export const Car3D = forwardRef<Car3DHandle, Car3DProps>(function Car3D({ className, children, ...props }, ref) {
  const snapRef = useRef<SnapshotFn | null>(null);
  useImperativeHandle(ref, () => ({
    snapshot: (view) =>
      snapRef.current ? snapRef.current(view) : Promise.reject(new Error("car-3d: modelo ainda não carregou")),
  }));
  return (
    <div className={className}>
      <Canvas gl={{ preserveDrawingBuffer: true, alpha: true }} camera={{ fov: 35, near: 0.05, far: 200 }} dpr={[1, 2]}>
        <ambientLight intensity={0.3} />
        <hemisphereLight args={["#ffffff", "#303030", 0.35]} />
        <directionalLight position={[5, 8, 6]} intensity={1.2} />
        <directionalLight position={[-6, 4, -5]} intensity={0.5} />
        <Studio />
        <Suspense fallback={null}>
          <Scene {...props} snapRef={snapRef} />
          {children}
        </Suspense>
      </Canvas>
    </div>
  );
});
