// Only generated geometry. No vault input or file-reading interface.
const { scene } = require('./geo')
const point = (east, north) => [east / 111195, north / 111195]
const lines = [
  [
    [0, 0],
    [10, 44],
    [63, 33],
    [74, 71],
    [106, 64],
    [123, 106],
    [165, 121],
    [183, 170],
    [208, 156],
    [251, 174],
    [291, 188],
  ],
  [
    [0, 0],
    [-39, 12],
    [-70, -19],
    [-123, -11],
    [-149, -60],
    [-170, -49],
    [-217, -70],
    [-236, -105],
  ],
  [
    [-70, -19],
    [-86, 30],
    [-59, 63],
    [-92, 115],
    [-114, 127],
    [-111, 174],
  ],
  [
    [-141, 206],
    [-155, 214],
    [-184, 202],
    [-221, 248],
    [-228, 282],
  ],
  [
    [74, 71],
    [112, 21],
    [138, 30],
    [176, -22],
    [174, -68],
    [218, -102],
  ],
]
const plan = scene([0, 0], {
  lines: lines.map((line) => line.map((v) => point(...v))),
  points: [],
})
plan.evidence = 'synthetic'
plan.source = 'Lantern Atlas fictional example'
plan.intent =
  'Test disconnected lines and a gap. No wall or depth measurements.'
console.log(JSON.stringify(plan, null, 2))
