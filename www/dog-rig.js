// The layered dog: places the layer images described in dog-rig.json into the SVG and swaps the
// face variants (eyes, eyebrows, mouth, collar colour). ksenia.js drives it through window.DogRig;
// the moving groups (#head, #earL, #tail...) and their CSS animations stay in the page.
(() => {
  const svg = document.getElementById('dogSvg');
  const images = {};
  document.querySelectorAll('#dogSvg image[data-layer]').forEach(el => { images[el.dataset.layer] = el; });
  let rig = null;
  // what the page asked for, applied as soon as the rig is loaded
  const state = { mood: '', level: 0, blink: false, tongue: false, face: {}, pupil: [0, 0] };

  function fileFor(name, variant) {
    const file = rig.layers[name].file;
    return typeof file === 'string' ? file : file[variant] || Object.values(file)[0];
  }

  function show(name, variant) {
    const el = images[name];
    if (el && rig) el.setAttribute('href', `/${fileFor(name, variant)}`);
  }

  function mouthVariant() {
    // While she talks the mouth follows the voice; when it is closed the mood's mouth shows.
    let variant = 'closed';
    for (const [from, name] of rig.mouthLevels) if (state.level >= from) variant = name;
    return variant === 'closed' ? state.face.mouth || rig.moods[state.mood]?.mouth || 'closed' : variant;
  }

  function apply() {
    if (!rig) return;
    const mood = rig.moods[state.mood] || rig.moods[''];
    const eyes = state.face.eyes || mood.eyes;
    show('eyes', eyes);
    // the pupils' mask is the same eyes image, so they never move outside the eyes
    const mask = document.getElementById('eyeMaskImage');
    const eyeLayer = rig.layers.eyes;
    for (const a of ['x', 'y', 'width', 'height']) mask.setAttribute(a, eyeLayer[a]);
    mask.setAttribute('href', `/${fileFor('eyes', eyes)}`);
    show('brows', state.face.brows || mood.brows);
    show('mouth', mouthVariant());
    show('collar', state.face.collar || 'pink');
    const noPupils = rig.eyesWithoutPupils.includes(eyes);
    if (images.pupils) images.pupils.style.opacity = noPupils ? '0' : '1';
    if (images.lids) images.lids.style.opacity = noPupils ? '0' : '1';
    // the hanging tongue only goes with mouths that have none drawn in, or she shows two tongues
    const withTongue = (rig.tongueWithMouths || []).includes(mouthVariant());
    if (images.tongue) images.tongue.style.opacity = state.tongue && withTongue ? '1' : '0';
  }

  function place(data) {
    rig = data;
    for (const [name, layer] of Object.entries(rig.layers)) {
      const el = images[name];
      if (!el) continue;
      el.setAttribute('x', layer.x);
      el.setAttribute('y', layer.y);
      el.setAttribute('width', layer.width);
      el.setAttribute('height', layer.height);
      el.setAttribute('href', `/${fileFor(name, null)}`);
    }
    apply();
  }

  // every image the rig names, decoded, so the dog never appears half drawn
  function preload() {
    const files = new Set();
    for (const layer of Object.values(rig.layers)) {
      for (const f of typeof layer.file === 'string' ? [layer.file] : Object.values(layer.file)) files.add(f);
    }
    return Promise.all([...files].map(f => {
      const img = new Image();
      img.src = `/${f}`;
      return img.decode().catch(() => {});
    }));
  }

  const LOAD_WAIT_MS = 10000;
  const ready = Promise.race([
    fetch('/dog-rig.json').then(r => r.json()).then(place).then(preload),
    new Promise(resolve => setTimeout(resolve, LOAD_WAIT_MS)),
  ]).catch(() => {}).then(() => { svg.classList.add('rig-ready'); });

  window.DogRig = {
    ready,
    setMood(mood) { state.mood = mood || ''; apply(); },
    setFace(face) { Object.assign(state.face, face); apply(); },
    setMouthLevel(level) { state.level = level; apply(); },
    setTongue(on) { state.tongue = on; apply(); },
    setBlink(on) {
      state.blink = on;
      document.getElementById('lids').style.transform = on ? 'scaleY(1)' : 'scaleY(0)';
    },
    setPupilOffset(x, y) {
      state.pupil = [x, y];
      document.getElementById('pupils').style.transform = `translate(${x}px, ${y}px)`;
    },
  };
})();
