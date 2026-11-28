/**
 * Liquid glass refraction — the lens edge of Apple's Liquid Glass.
 *
 * Each surface gets an SVG displacement filter sized to it: a map, drawn from the
 * element's own rounded-rectangle shape, that bends what is behind the glass
 * along its rim (strongly at the very edge, fading to nothing a bezel-width in)
 * the way a thick convex pane would. The filter is applied through
 * `backdrop-filter: url(#…)`, which only Chromium renders; every other browser,
 * and touch devices (where the per-frame cost isn't worth it), keep the frosted
 * glass the stylesheet already gives the element.
 */
import type { Directive } from 'vue';

export type LiquidGlassOptions = {
  /** Width of the refracting rim, px. */
  bezel?: number;
  /** Strongest displacement at the edge, px. */
  depth?: number;
  /** Frost behind the lens, px. */
  blur?: number;
};

const SVG_NS = 'http://www.w3.org/2000/svg';

const canRefract = (() => {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') return false;
  const ua = navigator.userAgent;
  const chromium = /Chrome\/|Chromium\/|Edg\//.test(ua) && !/Firefox\//.test(ua);
  const coarse = window.matchMedia?.('(pointer: coarse)').matches;
  const reduced = window.matchMedia?.('(prefers-reduced-transparency: reduce)').matches;
  return chromium && !coarse && !reduced;
})();

let defs: SVGDefsElement | null = null;
let counter = 0;

const ensureDefs = () => {
  if (defs) return defs;
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('width', '0');
  svg.setAttribute('height', '0');
  svg.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden;pointer-events:none';
  defs = document.createElementNS(SVG_NS, 'defs');
  svg.appendChild(defs);
  document.body.appendChild(svg);
  return defs;
};

/** Displacement map for a rounded rectangle: R/G hold the x/y push, 0.5 = none. */
const drawMap = (width: number, height: number, radius: number, bezel: number) => {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (!context) return '';
  const image = context.createImageData(width, height);
  const data = image.data;
  const hw = width / 2;
  const hh = height / 2;
  const r = Math.min(radius, hw, hh);

  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const px = x + 0.5 - hw;
      const py = y + 0.5 - hh;
      const qx = Math.abs(px) - (hw - r);
      const qy = Math.abs(py) - (hh - r);
      let nx = 0;
      let ny = 0;
      let inset: number;
      if (qx > 0 && qy > 0) {
        const len = Math.hypot(qx, qy) || 1;
        inset = r - len;
        nx = (qx / len) * Math.sign(px);
        ny = (qy / len) * Math.sign(py);
      } else if (qx > qy) {
        inset = r - qx;
        nx = Math.sign(px);
      } else {
        inset = r - qy;
        ny = Math.sign(py);
      }
      let mx = 0;
      let my = 0;
      if (inset < bezel && inset >= 0) {
        // Circular lens profile: steep at the rim, flat towards the middle.
        const t = 1 - inset / bezel;
        const strength = 1 - Math.sqrt(Math.max(0, 1 - t * t));
        mx = -nx * strength;
        my = -ny * strength;
      }
      const i = (y * width + x) * 4;
      data[i] = Math.round(128 + mx * 127);
      data[i + 1] = Math.round(128 + my * 127);
      data[i + 2] = 128;
      data[i + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
  return canvas.toDataURL();
};

type GlassState = {
  id: string;
  filter: SVGFilterElement;
  image: SVGFEImageElement;
  displace: SVGFEDisplacementMapElement;
  observer: ResizeObserver;
  frame: number;
  size: string;
  options: Required<LiquidGlassOptions>;
};

const states = new WeakMap<HTMLElement, GlassState>();

const render = (element: HTMLElement, state: GlassState) => {
  const width = Math.round(element.offsetWidth);
  const height = Math.round(element.offsetHeight);
  if (width < 8 || height < 8) return;
  const radius = parseFloat(getComputedStyle(element).borderTopLeftRadius) || 0;
  const key = `${width}x${height}r${radius}`;
  if (key === state.size) return;
  state.size = key;

  const { bezel, depth, blur } = state.options;
  for (const node of [state.filter, state.image]) {
    node.setAttribute('x', '0');
    node.setAttribute('y', '0');
    node.setAttribute('width', String(width));
    node.setAttribute('height', String(height));
  }
  state.image.setAttribute('href', drawMap(width, height, radius, Math.min(bezel, width / 2, height / 2)));
  state.displace.setAttribute('scale', String(depth * 2));
  element.style.setProperty('backdrop-filter', `url(#${state.id}) blur(${blur}px) saturate(185%) brightness(1.06)`);
};

export const vLiquidGlass: Directive<HTMLElement, LiquidGlassOptions | undefined> = {
  mounted(element, binding) {
    if (!canRefract) return;
    const id = `ax-lg-${(counter += 1)}`;
    const filter = document.createElementNS(SVG_NS, 'filter');
    filter.setAttribute('id', id);
    filter.setAttribute('filterUnits', 'userSpaceOnUse');
    filter.setAttribute('primitiveUnits', 'userSpaceOnUse');
    filter.setAttribute('color-interpolation-filters', 'sRGB');
    const image = document.createElementNS(SVG_NS, 'feImage');
    image.setAttribute('result', 'map');
    image.setAttribute('preserveAspectRatio', 'none');
    const displace = document.createElementNS(SVG_NS, 'feDisplacementMap');
    displace.setAttribute('in', 'SourceGraphic');
    displace.setAttribute('in2', 'map');
    displace.setAttribute('xChannelSelector', 'R');
    displace.setAttribute('yChannelSelector', 'G');
    filter.append(image, displace);
    ensureDefs().appendChild(filter);

    const options = { bezel: 22, depth: 18, blur: 7, ...(binding.value || {}) };
    const state: GlassState = {
      id,
      filter,
      image,
      displace,
      frame: 0,
      size: '',
      options,
      observer: new ResizeObserver(() => {
        cancelAnimationFrame(state.frame);
        state.frame = requestAnimationFrame(() => render(element, state));
      }),
    };
    states.set(element, state);
    element.classList.add('has-refraction');
    state.observer.observe(element);
    render(element, state);
  },
  unmounted(element) {
    const state = states.get(element);
    if (!state) return;
    cancelAnimationFrame(state.frame);
    state.observer.disconnect();
    state.filter.remove();
    element.style.removeProperty('backdrop-filter');
    states.delete(element);
  },
};
