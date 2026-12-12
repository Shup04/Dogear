// Only catalog items, courses and their references appear in the graph.
// Cluster by course, then arrange materials around their strongest links.
const TAU = 2 * Math.PI
const GOLDEN = Math.PI * (3 - Math.sqrt(5))
const clamp = (x, low, high) => Math.max(low, Math.min(x, high))
const mono = '"JetBrains Mono", "Iosevka", ui-monospace, monospace'
const colors = {course: '#bc95ff', resource: '#cfc4fb', assignment: '#ff9951', note: '#8fe3c4'}
const gold = '#ffd28a'
const names = new Intl.Collator(undefined, {numeric: true})

function fraction(id) {
  let h = 2166136261
  for (const c of id) h = Math.imul(h ^ c.charCodeAt(0), 16777619)
  h = Math.imul(h ^ (h >>> 16), 0x7feb352d)
  h = Math.imul(h ^ (h >>> 15), 0x846ca68b)
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296
}

// Pack a readable initial view, then give each cluster its own depth, tilt
// and spread. Stable ordering keeps a course recognizable between visits.
function layout(courses, items, aspect) {
  const groups = courses.map(c => ({
    id: c.id, title: c.label || c.code, kind: 'course', children: [], stretchX: 1, stretchY: 1,
    label: c.label && c.label !== c.code ? c.label : c.code.replace(/^([a-z]+)_(\d+)_.*$/i, '$1 $2'),
    code: c.code.replaceAll('_', ' '), period: c.semester || c.term, named: c.label && c.label !== c.code,
    section: c.code.replace(/^([a-z]+)_(\d+)_(\w+)_(\d+)$/i, '$1 $2 · $3'),
  }))
  const nodes = new Map(groups.map(g => [g.id, g]))
  for (const item of items) {
    const group = nodes.get(item.course)
    if (!group) continue
    const point = {title: item.display || item.title, kind: item.kind, id: item.id, group}
    group.children.push(point)
    nodes.set(point.id, point)
  }
  const order = (a, b) => a.id.localeCompare(b.id)
  groups.sort((a, b) => b.children.length - a.children.length || order(a, b))
  const mean = items.length / Math.max(1, groups.length)
  const ratio = Math.sqrt(clamp(aspect, 0.72, 1.85))
  const depth = Math.sqrt(groups.length)
  const repeated = key => {
    const count = new Map()
    for (const g of groups) count.set(g[key], (count.get(g[key]) || 0) + 1)
    return count
  }
  const labels = repeated('label'), sections = repeated('section'), codes = repeated('code')
  for (const [i, g] of groups.entries()) {
    const t = i * GOLDEN + 0.34
    const seed = fraction(g.id)
    g.size = ((g.children.length + 8) / (mean + 8)) ** 0.42
    g.x = Math.cos(t) * Math.sqrt(i) * ratio * 1.74
    g.y = Math.sin(t) * Math.sqrt(i) / ratio * 1.74
    g.z = (seed - 0.46) * depth * 1.35
    if (groups.length === 3) {
      g.x = Math.cos(i * TAU / 3 + 0.38) * 1.32 * ratio
      g.y = Math.sin(i * TAU / 3 + 0.38) / ratio
    }
    g.home = {x: g.x, y: g.y, z: g.z}
    if (labels.get(g.label) > 1) {
      if (sections.get(g.section) === 1) g.byline = g.section
      else g.byline = codes.get(g.code) === 1 ? g.code : [g.code, g.period].filter(Boolean).join(' · ')
      if (!g.named) {
        g.label = g.byline
        g.byline = ''
      }
    }
  }
  for (const g of groups) g.children.sort((a, b) => names.compare(a.title, b.title) || order(a, b))
  return {groups, nodes}
}

// Exchange course positions when doing so shortens real bridges. Reusing
// the same occupied space avoids pulling all the material into one central
// knot. Penalise large jumps and reset to the exact home layout on toggle.
function placeCourses(groups, bridges) {
  for (const g of groups) {
    g.slot = g.home
    g.others = new Map()
  }
  for (const e of bridges) {
    const a = e.a.group, b = e.b.group
    const weight = (a.others.get(b) || 0) + e.weight
    a.others.set(b, weight)
    b.others.set(a, weight)
  }
  function cost(g, slot, skip) {
    let total = 0.13 * ((slot.x - g.home.x) ** 2 + (slot.y - g.home.y) ** 2)
    for (const [other,weight] of g.others) {
      if (other === skip) continue
      const target = other.slot
      total += Math.sqrt(weight) * Math.hypot(target.x - slot.x, target.y - slot.y, (target.z - slot.z) * 0.45)
    }
    return total
  }
  const active = groups.filter(g => g.others.size)
  for (let pass = 0; pass < 4; pass++) {
    let changed = false
    for (const a of active) {
      let best, gain = 0.1
      for (const b of active) {
        if (b === a) continue
        const before = cost(a, a.slot, b) + cost(b, b.slot, a)
        const after = cost(a, b.slot, b) + cost(b, a.slot, a)
        if (before - after > gain) {
          best = b
          gain = before - after
        }
      }
      if (!best) continue
      const slot = best.slot
      best.slot = a.slot
      a.slot = slot
      changed = true
    }
    if (!changed) break
  }
  for (const g of groups) Object.assign(g, g.slot)
  for (let pass = 0; pass < 18; pass++) {
    for (let i = 0; i < groups.length; i++) {
      const a = groups[i]
      for (let j = i + 1; j < groups.length; j++) {
        const b = groups[j]
        const dx = b.x - a.x, dy = b.y - a.y
        const length = Math.hypot(dx, dy) || 1
        const push = Math.max(0, (a.size + b.size) * 1.04 / length - 1) * 0.45
        a.x -= dx * push
        a.y -= dy * push
        b.x += dx * push
        b.y += dy * push
      }
    }
  }
}

// A short, deterministic spring solve runs when the topology changes, never
// during rotation. Work in course-local coordinates so a large archive only
// needs to check nearby materials for collisions, not every pair of files.
function placeMaterials(g) {
  const points = [...g.children].sort((a, b) => b.neighbors.size - a.neighbors.size || a.id.localeCompare(b.id))
  const n = points.length
  if (!n) return
  const gap = clamp(2.2 / Math.sqrt(n), 0.05, 0.63)
  const phase = fraction(g.id) * TAU
  // Seed each connected component in its own part of the course. Scattering
  // both ends independently would pull every link through the same centre.
  const remaining = new Set(points)
  const components = []
  for (const [i, p] of points.entries()) {
    const theta = phase + GOLDEN * i + fraction(p.id) * 0.45
    const r = n <= 7 ? 0.69 + 0.18 * (i % 2) : Math.sqrt((i + 2) / n) * (1.02 + fraction(p.id + 'r') * 0.37)
    p.x = Math.cos(theta) * r
    p.y = Math.sin(theta) * r
    p.z = fraction(p.id + 'z') * 1.5 - 0.75
    p.weight = Math.min(1, Math.log2(1 + p.neighbors.size) / 3)
    if (!remaining.delete(p) || !p.neighbors.size) continue
    const component = [p]
    for (const current of component) {
      const adjacent = [...current.neighbors].sort((a, b) => a.id.localeCompare(b.id))
      for (const next of adjacent) if (remaining.delete(next)) component.push(next)
    }
    components.push(component)
  }
  for (const [i, component] of components.entries()) {
    const angle = phase + GOLDEN * i
    const size = Math.sqrt(component.length / n)
    const orbit = (0.24 + 0.93 * Math.sqrt((i + 1) / components.length)) * (1 - size ** 2)
    const x = Math.cos(angle) * orbit, y = Math.sin(angle) * orbit
    for (const [j, p] of component.entries()) {
      const r = (size + gap * 0.5) * Math.sqrt(j / component.length)
      p.x = x + Math.cos(angle + GOLDEN * j) * r
      p.y = y + Math.sin(angle + GOLDEN * j) * r
    }
  }
  const local = g.edges.filter(e => e.a.group === e.b.group)
  const bridges = g.edges.filter(e => e.a.group !== e.b.group)
  for (let pass = 0; pass < 30; pass++) {
    for (const {a, b, weight} of local) {
      const dx = b.x - a.x, dy = b.y - a.y, dz = b.z - a.z
      const length = Math.hypot(dx, dy, dz * 0.4) || 1
      const rest = gap * (2.15 - 0.85 * weight)
      const pull = (1 - rest / length) * (0.11 + weight * 0.08)
      const ka = pull / Math.sqrt(a.neighbors.size), kb = pull / Math.sqrt(b.neighbors.size)
      a.x += dx * ka; b.x -= dx * kb
      a.y += dy * ka; b.y -= dy * kb
      a.z += dz * ka; b.z -= dz * kb
    }
    // Cross-course references pull their endpoints towards the facing side.
    for (const {a, b, weight} of bridges) {
      const [p, other] = a.group === g ? [a, b.group] : [b, a.group]
      const dx = other.x - g.x, dy = other.y - g.y
      const d = Math.hypot(dx, dy) || 1
      const force = (0.025 + weight * 0.025) / Math.sqrt(p.neighbors.size)
      p.x += (dx / d - p.x) * force
      p.y += (dy / d - p.y) * force
    }
    // Screen-plane separation prevents links from collapsing into one dot
    // on first load. Keep depth free for a genuinely spatial rotated view.
    points.sort((a,b) => a.x - b.x)
    for (let i = 0; i < n; i++) {
      const a = points[i]
      for (let j = i + 1; j < n; j++) {
        const b = points[j], dx = b.x - a.x, dy = b.y - a.y
        if (dx > gap) break
        if (Math.abs(dy) > gap) continue
        const push = Math.max(0, gap / (Math.hypot(dx, dy) || 1) - 1) * 0.46
        a.x -= dx * push; b.x += dx * push
        a.y -= dy * push; b.y += dy * push
      }
      const radius = Math.hypot(a.x, a.y) || 1
      const bound = clamp(radius, Math.max(0.32, gap), 1.37) / radius
      a.x *= bound
      a.y *= bound
    }
  }
  for (const p of points) {
    p.x = g.x + p.x * g.size
    p.y = g.y + p.y * g.size
    p.z = g.z + p.z * g.size
  }
}

// Reuse one light texture per color even when rotating thousands of points.
function light(color) {
  const tile = document.createElement('canvas')
  tile.width = tile.height = 96
  const c = tile.getContext('2d')
  const gradient = c.createRadialGradient(48, 48, 0, 48, 48, 48)
  for (const [pos, alpha] of [[0, 'ff'], [0.12, '86'], [0.27, '36'], [0.55, '11'], [1, '00']]) {
    gradient.addColorStop(pos, color + alpha)
  }
  c.fillStyle = gradient
  c.fillRect(0, 0, 96, 96)
  return tile
}

export function mountGraph(canvas, {courses, items, links = [], membership = false,
  onSelect, onOpen, onLocation, onZoom, onEdge}) {
  const ctx = canvas.getContext('2d')
  const sprites = Object.fromEntries(Object.entries(colors).map(([kind, hex]) => [kind, light(hex)]))
  const controller = new AbortController()
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  let width, height, densityRatio, groups, nodes, distance, fit, edges, labels = [], compact
  let top, bottom, centerY, spanY, pendingEdge, edgeIndex, edgePointer, bridgeOpacity
  let yaw = 0, pitch = 0, panX = 0, panY = 0, scale = 1
  let selected, hovered, pending, motion = false, animation, previous = 0, frame = 0
  let cursor = null
  let filter = null
  const pointers = new Map()

  function attachLocation(edge, parent, path, location) {
    if (!location || location === 'title') return
    const marker = {title: location, parent, citation: {id: parent.id, path, location}}
    for (const p of [edge, edge.a, edge.b]) {
      if (!p.locations.some(q => q.parent === parent && q.title === location && q.citation.path === path)) {
        p.locations.push(marker)
      }
    }
  }

  const edgeKey = link => [link.source, link.target].sort().join('\0')

  // Filtering keeps the same layout so the reader can see which clusters
  // contain a topic, then clear the query without losing the view.
  function filterLinks(matches) {
    if (!matches && !filter) return
    filter = matches ? {
      edges: new Set(matches.map(edgeKey)),
      nodes: new Set(matches.flatMap(l => [l.source, l.target])),
    } : null
    hovered = cursor = null
    invalidate()
  }

  function included(p) {
    if (!filter) return true
    if (p.link) return filter.edges.has(p.key)
    return p.children ? p.children.some(child => filter.nodes.has(child.id)) : filter.nodes.has(p.id)
  }

  function setLinks(next) {
    links = next
    if (!nodes) return
    const old = edgeIndex
    edgeIndex = new Map()
    if (hovered?.citation || cursor?.citation || hovered?.link || cursor?.link) hovered = cursor = null
    for (const p of nodes.values()) {
      p.neighbors = new Set()
      p.locations = []
      if (p.children) p.edges = []
    }
    // A saved citation takes precedence over another suggested passage.
    for (const link of [...links].sort((a, b) => Number(!!a.suggested) - Number(!!b.suggested))) {
      const a = nodes.get(link.source), b = nodes.get(link.target)
      if (!a?.group || !b?.group || a === b) continue
      const key = edgeKey(link)
      let edge = edgeIndex.get(key)
      if (!edge) {
        const suggested = !!link.suggested
        const weight = suggested ? clamp(link.weight ?? 0.65, 0, 1) : 1
        edge = {key, link, a, b, suggested, weight, locations: [], neighbors: new Set([a, b])}
        edgeIndex.set(key, edge)
        a.neighbors.add(b)
        b.neighbors.add(a)
        a.group.edges.push(edge)
        if (b.group !== a.group) b.group.edges.push(edge)
      }
      // Each item pair gets one edge, but can have several different page,
      // slide, and time references. Preserve them all in the detail view.
      if (!link.suggested) {
        const {source, target} = link.evidence || {}
        attachLocation(edge, a, source?.path, source?.location)
        attachLocation(edge, b, target?.path, target?.location || link.locator)
      }
    }
    edges = [...edgeIndex.values()]
    const bridges = edges.filter(e => e.a.group !== e.b.group)
    bridgeOpacity = clamp(4 / Math.sqrt(bridges.length), 0.47, 1) * (width < 700 ? 0.78 : 1)
    if (selected?.link) {
      selected = edgeIndex.get(selected.key)
      if (!selected) reset()
    }
    if (width && height && (old?.size !== edges.length || edges.some(e => old.get(e.key)?.weight !== e.weight))) {
      placeCourses(groups, bridges.sort((a,b) => a.key.localeCompare(b.key)))
      for (const g of groups) {
        g.edges.sort((a, b) => a.key.localeCompare(b.key))
        placeMaterials(g)
      }
      fitCourses()
      project()
      if (selected && !panX && !panY && !animation) frameSelection(selected)
    }
    if (pendingEdge && old) focusEdge(pendingEdge)
    invalidate()
  }

  function fitCourses() {
    const low = axis => Math.min(...groups.map(p => p[axis] - p.size * 1.2))
    const high = axis => Math.max(...groups.map(p => p[axis] + p.size * 1.2))
    const spanX = groups.length ? high('x') - low('x') : 2
    const graphHeight = groups.length ? high('y') - low('y') : 2
    distance = 2.35 * Math.max(spanX, graphHeight)
    fit = Math.min(width / spanX, spanY / graphHeight) * 0.97
    const x = low('x') + spanX / 2, y = low('y') + graphHeight / 2
    for (const p of nodes.values()) {
      p.x -= x
      p.y -= y
      const projected = distance / (distance - p.z)
      fit = Math.min(fit, width * 0.48 / Math.abs(p.x * projected), spanY * 0.49 / Math.abs(p.y * projected))
    }
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2.5)
    if (width === canvas.clientWidth && height === canvas.clientHeight && densityRatio === dpr) return
    densityRatio = dpr
    width = canvas.clientWidth
    height = canvas.clientHeight
    if (!width || !height) return
    top = Math.min(64, height * 0.19)
    bottom = height - Math.min(width <= 890 ? 106 : 78, height * 0.23)
    centerY = (top + bottom) / 2
    spanY = bottom - top
    compact = items.length > 250 ? clamp(Math.sqrt(width * spanY / 1100000), 0.56, 1) : 1
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    const graph = layout(courses, items, width / spanY)
    groups = graph.groups
    nodes = graph.nodes
    const target = pending || selected?.id
    const link = pendingEdge || selected?.link
    selected = null
    hovered = cursor = null
    labels = []
    edgeIndex = null
    setLinks(links)
    selected = link ? edgeIndex.get(edgeKey(link)) : nodes.get(target)
    project()
    if (selected && (pending || pendingEdge || animation || (!panX && !panY))) frameSelection(selected)
    pending = pendingEdge = null
  }

  function project() {
    const sy = Math.sin(yaw), cy = Math.cos(yaw), sx = Math.sin(pitch), cx = Math.cos(pitch)
    function rotate(p) {
      const z = p.z * cy - p.x * sy
      const perspective = distance / (distance - z * cx - p.y * sx)
      p.px = (p.x * cy + p.z * sy) * perspective
      p.py = (p.y * cx - z * sx) * perspective
      p.depth = perspective
    }
    for (const p of nodes.values()) rotate(p)
    if (selected?.link) {
      selected.px = (selected.a.px + selected.b.px) / 2
      selected.py = (selected.a.py + selected.b.py) / 2
    }
    const originX = width / 2 + panX - (selected?.px || 0) * scale * fit
    const originY = centerY + panY - (selected?.py || 0) * scale * fit
    const density = clamp(4.1 - Math.log10(items.length) * 0.63, 1.9, 4) + (items.length < 40 ? 1.4 : 0)
    for (const p of nodes.values()) {
      p.u = originX + p.px * scale * fit
      p.v = originY + p.py * scale * fit
      p.active = selected ? p === selected || p === selected.group || p.group === selected ||
        selected.neighbors.has(p) || (!selected.neighbors.size && p.group && p.group === selected.group) : included(p)
      const radius = p.group ? density * (0.61 + p.weight * 0.91) :
        (items.length < 40 ? 8 : 4.6) + 0.19 * Math.sqrt(p.children.length)
      p.r = radius * p.depth * clamp(scale ** 0.36, 0.65, p.group ? 2.2 : 1.45)
      if (!selected || !p.active) p.r *= p.group ? compact : Math.max(0.77, compact)
      if (selected && p.group === selected) p.r = Math.max(3.7, p.r)
    }
    if (selected?.children?.length) expandCourse(selected, animation?.progress ?? 1)
    for (const e of edges) {
      e.u = (e.a.u + e.b.u) / 2
      e.v = (e.a.v + e.b.v) / 2
    }
    const points = []
    for (const p of nodes.values()) {
      p.visible = p.u > -20 && p.u < width + 20 && p.v > -20 && p.v < height + 20
      if (p.visible) points.push(p)
    }
    function order(p) {
      if (p === selected || p === hovered) return 4
      if (selected?.neighbors.has(p)) return 3
      return p.depth
    }
    return points.sort((a, b) => order(a) - order(b))
  }

  function expandCourse(group, amount) {
    // Open up the center of the projected cluster. A short screen-space
    // collision pass gives every material a distinct hit target, even when
    // two documents sit directly behind one another in the 3D projection.
    const children = group.children
    const spacing = clamp(Math.sqrt(width * spanY / children.length) * 0.52, 14, 38)
    for (const p of children) {
      p.u += (p.u - group.u) * (group.stretchX - 1) * amount
      p.v += (p.v - group.v) * (group.stretchY - 1) * amount
      const angle = Math.atan2(p.v - group.v, p.u - group.u)
      const gap = Math.max(0, 42 - Math.hypot(p.u - group.u, p.v - group.v))
      p.u += Math.cos(angle) * gap * amount
      p.v += Math.sin(angle) * gap * amount
    }
    if (children.length > 250) return
    for (let pass = 0; pass < 4; pass++) {
      for (const [i, a] of children.entries()) {
        for (let j = i + 1; j < children.length; j++) {
          const b = children[j]
          const dx = b.u - a.u, dy = b.v - a.v
          if (Math.abs(dx) > spacing || Math.abs(dy) > spacing) continue
          const push = Math.max(0, spacing / (Math.hypot(dx, dy) || 1) - 1) * 0.5 * amount
          a.u -= dx * push
          a.v -= dy * push
          b.u += dx * push
          b.v += dy * push
        }
      }
    }
  }

  function shine(p, radius, alpha) {
    ctx.globalAlpha = alpha * compact
    ctx.drawImage(sprites[p.kind] || sprites.resource, p.u - radius, p.v - radius, radius * 2, radius * 2)
  }

  function circle(p, radius) {
    ctx.beginPath()
    ctx.arc(p.u, p.v, radius, 0, TAU)
  }

  function point(p) {
    const main = !p.group
    const highlight = p === hovered || p === selected || hovered?.link && hovered.neighbors.has(p) ||
      selected?.link && selected.neighbors.has(p)
    const color = colors[p.kind] || colors.resource
    const isolated = p.group && !p.neighbors.size && edges.length && !selected
    const strength = highlight ? 1 : !p.active ? 0.035 :
      clamp(0.88 + 1.4 * (p.depth - 1), 0.48, 1) * (isolated ? 0.56 : 1)
    const r = highlight ? Math.max(5, p.r) : p.r
    if (!isolated || highlight) shine(p, r * (main ? 7 : 4.2), strength * (main || highlight ? 1 : 0.7))
    ctx.globalAlpha = strength
    circle(p, r)
    ctx.fillStyle = color
    ctx.fill()
    if (main || highlight || p.weight > 0.75 && r > 3.2) {
      circle(p, r * 0.55)
      ctx.fillStyle = '#fff9fa'
      ctx.fill()
      circle(p, r + (highlight ? 6 : 3))
      ctx.globalAlpha = strength * (highlight ? 1 : 0.5)
      ctx.lineWidth = highlight ? 1.4 : 0.8
      ctx.strokeStyle = highlight ? '#ffae73' : color
      ctx.stroke()
    }
  }

  function incident(edge, p) {
    return edge === p || edge.a === p || edge.b === p || edge.a.group === p || edge.b.group === p
  }

  function drawEdges() {
    // Course membership sits behind the higher contrast citation layer.
    ctx.lineWidth = 0.7
    ctx.strokeStyle = '#bba0f7'
    for (const g of groups) {
      if (!g.children.length || !included(g)) continue
      shine(g, clamp(g.size * fit * scale * 1.8, 90, 340), selected && selected !== g ? 0.05 : 0.19)
      if (!membership) continue
      ctx.globalAlpha = selected && selected !== g ? 0.04 : g === hovered || items.length < 40 ? 0.35 : 0.17
      ctx.beginPath()
      for (const p of g.children) {
        if ((!p.visible && !g.visible) || !included(p)) continue
        ctx.moveTo(g.u, g.v)
        const cx = (g.u + p.u) / 2 + (g.v - p.v) * 0.13
        const cy = (g.v + p.v) / 2 + (p.u - g.u) * 0.13
        ctx.quadraticCurveTo(cx, cy, p.u, p.v)
      }
      ctx.stroke()
    }
    const focus = (hovered && !hovered.citation ? hovered : selected)
    for (const e of edges) {
      if (!included(e)) continue
      const {a, b, suggested, weight} = e
      if (Math.max(a.u, b.u) < 0 || Math.min(a.u, b.u) > width ||
          Math.max(a.v, b.v) < 0 || Math.min(a.v, b.v) > height) continue
      const related = focus && incident(e, focus)
      const hot = selected === e || hovered === e
      const alpha = suggested ? (0.43 + weight * 0.5) * (a.group === b.group ? 1 : bridgeOpacity) : 0.89
      ctx.globalAlpha = hot ? 1 : related ? (focus.children ? 0.82 : 1) : focus ? 0.035 : alpha * Math.max(0.77, compact)
      ctx.strokeStyle = suggested ? (hot ? '#ffbf88' : '#ff9d5c') : (hot ? '#f4dcff' : '#c8acf9')
      ctx.lineWidth = hot ? 2.8 : related ? (focus.children ? 1.25 : 1.75) : suggested ? 0.86 + weight * 0.59 : 1.35
      if (suggested) ctx.setLineDash(hot ? [7, 4] : [4, 3])
      ctx.beginPath()
      ctx.moveTo(a.u, a.v)
      ctx.lineTo(b.u, b.v)
      ctx.stroke()
      if (suggested) ctx.setLineDash([])
    }
  }

  function shorten(text, max, keepEnd = false) {
    if (text.length <= max) return text
    // Lectures often share a long title and differ only by a week or file
    // number at the end. Slice by code point to avoid splitting a symbol.
    const chars = [...text]
    if (chars.length <= max) return text
    const tail = keepEnd ? Math.floor(max * 0.4) : 0
    return chars.slice(0, max - tail - 1).join('').trimEnd() + '…' +
      chars.slice(chars.length - tail).join('').trimStart()
  }

  function drawLabels(points) {
    labels = []
    const exploring = !!selected?.children
    const max = exploring ? clamp(Math.round(width * spanY / 24400), 6, 26) :
      clamp(Math.round(width * spanY / 44500), 3, 22)
    const candidates = points.filter(p => p.active && (filter || !p.group || p === selected ||
      selected || items.length <= 40 || p.group.size * fit * scale > 145))
    function score(p) {
      if (p === selected || p === hovered || hovered?.link && hovered.neighbors.has(p)) return 1000
      return p.group ? p.neighbors.size * 0.25 + p.weight + p.depth : 10 + p.size + p.depth + Math.log1p(p.edges.length) * 0.29
    }
    candidates.sort((a, b) => score(b) - score(a))
    const bright = points.filter(p => p.active && p.group && p.neighbors.size)
    ctx.textBaseline = 'middle'
    ctx.lineJoin = 'round'
    for (const p of candidates) {
      if (labels.length >= max) break
      const course = !p.group
      const maxChars = width < 500 ? clamp(Math.floor((width / 2 - 50) / 7.3), 8, 18) :
        exploring ? clamp(Math.floor(width / 34), 24, 40) : 29
      const name = shorten(p.label || p.title, maxChars, !course)
      const count = course && p.children.length
      const links = filter && course ? p.edges.filter(included).length : p.edges?.length || 0
      const subtitle = p.byline || (links ? links + (links === 1 ? ' connection' : ' connections') :
        count ? count + (count === 1 ? ' item' : ' items') : '')
      const font = (course ? '600 12px ' : '12px ') + mono
      ctx.font = '11px ' + mono
      const countWidth = subtitle ? ctx.measureText(subtitle).width : 0
      ctx.font = font
      const w = Math.max(ctx.measureText(name).width, countWidth)
      const h = subtitle ? 31 : 17
      const side = p.u < width / 2 ? -1 : 1
      const offset = p.v < centerY ? -1 : 1
      const positions = [[side, offset], [-side, offset], [side, -offset], [-side, -offset]]
      if (course && !selected) positions.push(...positions.map(([dx,dy]) => [dx,dy,24]))
      if (selected?.link) positions.push(...positions.map(([dx,dy]) => [dx,dy * 3]))
      let best
      for (const [dx, dy, extra = 0] of positions) {
        const x = p.u + dx * (p.r + 22 + extra) - (dx < 0 ? w : 0)
        const y = p.v + dy * ((course ? 22 : 12) + extra * 0.7) - h / 2
        if (x < 14 || x + w > width - 14 || y < top || y + h > bottom) continue
        const overlaps = rect => x < rect.x + rect.w + 16 && rect.x < x + w + 16 &&
          y < rect.y + rect.h + 14 && rect.y < y + h + 14
        const obstacles = exploring || selected?.link ? candidates : groups
        const gap = exploring ? 8 : 18
        if (labels.some(overlaps) || (p !== selected && obstacles.some(g => g.active && g !== p && g.u > x - gap &&
          g.u < x + w + gap && g.v > y - gap && g.v < y + h + gap))) continue
        // Course names should sit in the quiet gaps between clusters. Prefer
        // the nearest available corner with fewer linked dots underneath.
        let cost = extra ? 1 : 0
        if (course && !selected) for (const q of bright) {
          if (q.u >= x - 4 && q.u <= x + w + 4 && q.v >= y - 4 && q.v <= y + h + 4) cost++
        }
        if (!best || cost < best.cost) best = {x, y, dx, dy, cost}
        if (!cost) break
      }
      if (best) {
        const {x, y, dx, dy} = best
        labels.push({x, y, w, h, p})
        const tip = dx > 0 ? x - 4 : x + w + 4
        ctx.globalAlpha = 0.63
        ctx.strokeStyle = '#ab92cf'
        ctx.lineWidth = 0.8
        ctx.beginPath()
        ctx.moveTo(p.u + dx * p.r, p.v + dy * p.r)
        ctx.lineTo(tip - dx * 7, y + h / 2)
        ctx.lineTo(tip, y + h / 2)
        ctx.stroke()
        ctx.globalAlpha = 1
        ctx.lineWidth = course ? 6 : 4
        ctx.strokeStyle = '#121016ee'
        ctx.fillStyle = p === selected || p === hovered ? '#ffb77d' : course ? '#eee4ff' : '#ded5ed'
        ctx.strokeText(name, x, y + 8)
        ctx.fillText(name, x, y + 8)
        if (subtitle) {
          ctx.font = '11px ' + mono
          ctx.fillStyle = '#b2a4c4'
          ctx.strokeText(subtitle, x, y + 23)
          ctx.fillText(subtitle, x, y + 23)
        }
      }
    }
  }

  function drawLocations(points) {
    if (!selected?.locations.length) return
    const entries = selected.locations
    const start = Math.max(0, entries.indexOf(cursor))
    if (cursor?.citation) {
      // The keyboard still exposes a location's tooltip when the viewport
      // is too narrow to place a separate label next to the source.
      cursor.u = cursor.parent.u
      cursor.v = cursor.parent.v
    }
    // Keep the familiar shape of the link graph. Location diamonds attach to
    // their actual document and can be paged through when labels fill the view.
    const max = clamp(Math.floor(width * height / 72000), 3, 10)
    let count = 0
    ctx.font = '600 11px ' + mono
    for (let i = 0; i < entries.length && count < max; i++) {
      const p = entries[(i + start) % entries.length]
      const parent = p.parent
      if (!parent.visible) continue
      const text = shorten(p.title, width < 500 ? 14 : 24)
      const w = ctx.measureText(text).width + 23
      for (const dy of [-41, 41, -68, 68, -95, 95]) {
        const y = parent.v + dy
        const right = parent.u + w + 40 < width
        const x = parent.u + (right ? 18 : -w - 18)
        if (x < 10 || y < top + 10 || y > bottom - 10) continue
        if (labels.some(l => x < l.x + l.w + 6 && x + w + 6 > l.x && y + 12 > l.y && y - 12 < l.y + l.h)) continue
        if (points.some(q => q.active && q.u > x - 5 && q.u < x + w + 5 && Math.abs(q.v - y) < 14)) continue
        p.u = right ? x + 7 : x + w - 7
        p.v = y
        ctx.globalAlpha = p === hovered ? 1 : 0.84
        ctx.strokeStyle = gold
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(parent.u, parent.v)
        ctx.lineTo(p.u, y)
        ctx.stroke()
        ctx.save()
        ctx.translate(p.u, y)
        ctx.rotate(Math.PI / 4)
        ctx.fillStyle = p === hovered ? gold : '#2a2020'
        ctx.fillRect(-4, -4, 8, 8)
        ctx.strokeRect(-4, -4, 8, 8)
        ctx.restore()
        ctx.globalAlpha = 1
        ctx.strokeStyle = '#121016'
        ctx.fillStyle = gold
        ctx.lineWidth = 4
        ctx.strokeText(text, right ? x + 19 : x, y)
        ctx.fillText(text, right ? x + 19 : x, y)
        labels.push({x, y: y - 10, w, h: 20, p})
        count++
        break
      }
    }
  }

  function tooltip(p) {
    ctx.globalAlpha = 1
    ctx.font = '12px ' + mono
    const chars = clamp(Math.floor((width - 54) / ctx.measureText('M').width), 8, 68)
    const title = p.link ? shorten(p.a.title, Math.floor((chars - 3)/2), true) + ' ↔ ' +
      shorten(p.b.title, Math.floor((chars - 3)/2), true) : shorten(p.parent?.title || p.title, chars, !p.children)
    let detail
    if (p.link) detail = p.link.reason || p.link.evidence?.reason || p.link.locator ||
      (p.suggested ? 'Suggested connection' : 'Saved connection')
    else if (p.citation) detail = 'Open ' + p.title
    else if (p.group) detail = p.group.title + ' · ' + p.kind
    else detail = p.code + ' · ' + p.children.length + (p.children.length === 1 ? ' item' : ' items')
    const info = shorten(detail, chars)
    const w = Math.min(width - 16, Math.max(ctx.measureText(title).width, ctx.measureText(info).width) + 22)
    const anchor = p.link && edgePointer ? edgePointer : p
    const x = clamp(anchor.u - w / 2, 8, width - w - 8)
    const y = clamp(anchor.v < top + 73 ? anchor.v + 23 : anchor.v - 73, top, bottom - 49)
    ctx.fillStyle = '#241e2e'
    ctx.strokeStyle = '#645171'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.roundRect(x, y, w, 49, 6)
    ctx.fill()
    ctx.stroke()
    ctx.fillStyle = '#fff1fa'
    ctx.fillText(title, x + 11, y + 15, w - 22)
    ctx.fillStyle = p.suggested ? '#ffb77d' : '#c9b6dc'
    ctx.fillText(info, x + 11, y + 34, w - 22)
  }

  function draw(time) {
    frame = 0
    if (!width || !height) return
    if (animation) {
      const progress = clamp((time - animation.time) / 410, 0, 1)
      const t = (1 - progress) ** 4
      animation.progress = 1 - t
      panX = animation.x * t
      panY = animation.y * t
      scale = animation.to + (animation.from - animation.to) * t
      onZoom?.(Math.round(scale * 100))
      if (!t) animation = null
    }
    const spin = motion && !hovered && !pointers.size
    if (spin) yaw += Math.min(50, time - previous) * 0.000056
    previous = time
    ctx.clearRect(0, 0, width, height)
    const points = project()
    ctx.save()
    ctx.beginPath()
    ctx.rect(0, top - 9, width, spanY + 18)
    ctx.clip()
    drawEdges()
    for (const p of points) point(p)
    drawLabels(points)
    drawLocations(points)
    if (hovered && Number.isFinite(hovered.u)) tooltip(hovered)
    ctx.restore()
    if (spin || animation) invalidate()
  }

  function invalidate() {
    if (!frame && !controller.signal.aborted) frame = requestAnimationFrame(draw)
  }

  function focus(id) {
    if (!width || !height) {
      pending = id
      pendingEdge = null
      return
    }
    pending = null
    const p = nodes?.get(id)
    if (p) frameSelection(p)
  }

  function focusEdge(link) {
    pending = null
    pendingEdge = link
    if (!link) {
      if (selected?.link) reset()
      return
    }
    const edge = edgeIndex?.get(edgeKey(link))
    if (!width || !height || !edge) return
    pendingEdge = null
    frameSelection(edge)
  }

  function frameSelection(p) {
    if (p.link) {
      p.px = (p.a.px + p.b.px) / 2
      p.py = (p.a.py + p.b.py) / 2
    }
    const size = p.group?.size || p.size || 1
    const groupScale = Math.min(width, spanY) * (p.group ? 0.53 : 0.45) / (fit * size)
    const margin = p.link ? 0.24 : 0.405
    let fx = Infinity, fy = Infinity
    for (const n of p.children || p.neighbors) {
      fx = Math.min(fx, width * margin / (fit * Math.abs(n.px - p.px)))
      fy = Math.min(fy, spanY * margin / (fit * Math.abs(n.py - p.py)))
    }
    const target = p.link ? 20 : p.group && p.neighbors.size ? groupScale * 1.67 : groupScale
    const to = clamp(Math.min(target, fx, fy), 0.35, 20)
    if (p.children) {
      p.stretchX = clamp(fx / to, 1, 1.8)
      p.stretchY = clamp(fy / to, 1, 1.8)
    }
    animation = {time: performance.now(), x: p.u - width / 2, y: p.v - centerY, from: scale, to}
    if (reduced.matches || !Number.isFinite(p.u)) animation.time -= 500
    selected = p
    hovered = cursor = null
    invalidate()
  }

  function zoom(factor, x = width / 2, y = centerY) {
    animation = null
    const next = clamp(scale * factor, 0.35, 20)
    panX += (x - width / 2 - panX) * (1 - next / scale)
    panY += (y - centerY - panY) * (1 - next / scale)
    scale = next
    hovered = cursor = null
    onZoom?.(Math.round(scale * 100))
    invalidate()
  }

  function reset() {
    selected = hovered = animation = pending = pendingEdge = cursor = null
    yaw = pitch = panX = panY = 0
    scale = 1
    onZoom?.(100)
    invalidate()
  }

  function pick(x, y, padding) {
    if (y < top - 9 || y > bottom + 9) return
    // Direct hits on course members have priority over nearby labels.
    if (selected?.children) {
      const material = selected.children.find(p => Math.hypot(p.u - x, p.v - y) < p.r + 3)
      if (material) return material
    }
    const label = labels.find(l => x >= l.x && x <= l.x + l.w && y >= l.y && y <= l.y + l.h)
    if (label) return label.p
    let best, min = Infinity
    for (const p of nodes.values()) {
      if (!p.visible || !p.active) continue
      const d = Math.hypot(p.u - x, p.v - y) - p.r
      if (d < padding && d < min) {
        best = p
        min = d
      }
    }
    if (best || !onEdge) return best
    // Pick the nearest segment, ignoring the gaps in the dashed stroke.
    // Labels and dots above already took priority over their connections.
    min = padding
    for (const edge of edges) {
      if (!included(edge) || selected && !incident(edge, selected)) continue
      const {a, b} = edge
      const dx = b.u - a.u, dy = b.v - a.v
      const length2 = dx * dx + dy * dy
      if (!length2) continue
      const t = ((x - a.u) * dx + (y - a.v) * dy) / length2
      if (t < 0 || t > 1) continue
      const d = Math.hypot(a.u + t * dx - x, a.v + t * dy - y)
      if (d < min) {
        min = d
        best = edge
      }
    }
    return best
  }

  function listen(name, handler, options = {}) {
    canvas.addEventListener(name, handler, {...options, signal: controller.signal})
  }

  function open(p) {
    if (p?.link) {
      focusEdge(p.link)
      onEdge?.(p.link)
    } else if (p?.citation) {
      if (onLocation) onLocation(p.citation)
      else onOpen?.(p.parent.id)
    } else if (p?.group) onOpen?.(p.id)
  }

  let lastTap, dragged
  canvas.style.touchAction = 'none'
  canvas.style.cursor = 'grab'
  canvas.tabIndex = 0
  listen('pointerdown', e => {
    canvas.setPointerCapture(e.pointerId)
    pointers.set(e.pointerId, {x: e.offsetX, y: e.offsetY, pan: e.shiftKey || e.button !== 0})
    dragged = pointers.size > 1
    hovered = cursor = animation = null
    canvas.style.cursor = 'grabbing'
  })
  listen('pointermove', e => {
    const x = e.offsetX, y = e.offsetY
    const p = pointers.get(e.pointerId)
    if (!p) {
      const hit = pick(x, y, 5)
      if (hit === hovered) return
      hovered = hit
      edgePointer = hit?.link ? {u:x, v:y} : null
      cursor = null
      canvas.style.cursor = hovered ? 'pointer' : 'grab'
    } else {
      const dx = x - p.x, dy = y - p.y
      if (!dragged && Math.hypot(dx, dy) < 4) return
      dragged = true
      if (pointers.size === 2) {
        const q = [...pointers.values()].find(other => other !== p)
        const before = Math.max(1, Math.hypot(q.x - p.x, q.y - p.y))
        zoom(Math.hypot(q.x - x, q.y - y) / before, (q.x + p.x) / 2, (q.y + p.y) / 2)
        panX += dx / 2
        panY += dy / 2
      } else if (p.pan) {
        panX += dx
        panY += dy
      } else {
        yaw += dx * 0.006
        pitch = clamp(pitch - dy * 0.006, -Math.PI / 2, Math.PI / 2)
      }
      Object.assign(p, {x, y})
    }
    invalidate()
  })
  listen('lostpointercapture', e => {
    pointers.delete(e.pointerId)
    canvas.style.cursor = 'grab'
    invalidate()
  })
  listen('pointerup', e => {
    if (!pointers.delete(e.pointerId) || dragged || e.button !== 0) return
    const x = e.offsetX, y = e.offsetY, time = performance.now()
    if (lastTap && time - lastTap.time < 400 && Math.hypot(x - lastTap.x, y - lastTap.y) < 8) {
      open(lastTap.p)
      lastTap = null
      return
    }
    const p = pick(x, y, e.pointerType === 'touch' ? 11 : 5)
    if (p?.citation || p?.link) return open(p)
    lastTap = p && {x, y, time, p}
    if (p) focus(p.id)
    else {
      panX -= (selected?.px || 0) * scale * fit
      panY -= (selected?.py || 0) * scale * fit
      selected = null
      invalidate()
    }
    onSelect?.(p?.id ?? null)
  })
  listen('pointerleave', () => {
    hovered = null
    invalidate()
  })
  listen('contextmenu', e => e.preventDefault())
  listen('wheel', e => {
    if (e.ctrlKey || e.metaKey) return
    e.preventDefault()
    const speed = e.deltaMode ? 0.04 : 0.0017
    zoom(Math.exp(-e.deltaY * speed), e.offsetX, e.offsetY)
  }, {passive: false})
  listen('keydown', e => {
    if (e.defaultPrevented || e.isComposing || e.altKey || e.ctrlKey || e.metaKey) return
    switch (e.key) {
      case 'ArrowLeft': yaw -= 0.1; break
      case 'ArrowRight': yaw += 0.1; break
      case 'ArrowUp': pitch += 0.1; break
      case 'ArrowDown': pitch -= 0.1; break
      case 'Home': reset(); onSelect?.(null); break
      case 'PageDown':
      case 'PageUp': {
        const choices = e.shiftKey && onEdge ?
          (selected?.link || !selected ? edges : edges.filter(edge => incident(edge, selected))) :
          selected?.children || selected?.locations || groups
        const list = filter ? choices.filter(included) : choices
        if (!list.length) return
        const forward = e.key === 'PageDown'
        const current = cursor || (e.shiftKey && selected?.link ? selected : null)
        const at = current && list.includes(current) ? list.indexOf(current) : forward ? -1 : 0
        cursor = hovered = list[(at + (forward ? 1 : -1) + list.length) % list.length]
        const p = cursor.parent || cursor
        edgePointer = null
        if (p.u < 10 || p.u > width - 10 || p.v < top || p.v > bottom) {
          panX += width / 2 - p.u
          panY += centerY - p.v
        }
        break
      }
      case 'Enter':
        if (cursor?.children) {
          const id = cursor.id
          focus(id)
          onSelect?.(id)
        } else open(cursor || selected)
        break
      default: return
    }
    e.preventDefault()
    invalidate()
  })

  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  document.fonts.ready.then(invalidate)
  resize()
  return {
    reset, zoom, focus, focusEdge, setLinks, filterLinks,
    setMembership(enabled) { membership = enabled; invalidate() },
    setMotion(enabled) { motion = enabled; invalidate() },
    destroy() {
      controller.abort()
      observer.disconnect()
      cancelAnimationFrame(frame)
    },
  }
}
