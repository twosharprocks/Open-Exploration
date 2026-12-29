// Fictional, local-only station coordinates. No real source data or vault input.
const t = require('./tml')
const { deflateRawSync } = require('zlib')
const stations = [
  [0, 0, 0],
  [6, 5, 3],
  [10, 4, 5],
  [15, 8, 7],
  [23, 10, 9],
  [30, 8, 10],
  [36, 9, 12],
  [38, 16, 15],
  [44, 19, 16],
  [49, 22, 14],
  [55, 19, 11],
  [61, 24, 10],
  [70, 23, 11],
  [74, 26, 10],
  [78, 35, 14],
  [81, 38, 18],
  [89, 40, 19],
  [95, 44, 21],
  [102, 40, 20],
  [16, 16, 10, 3],
  [18, 22, 13],
  [22, 29, 14],
  [31, 30, 17],
  [34, 36, 16],
  [42, 35, 14],
  [50, 38, 12],
  [51, 28, 13],
  [50, 23, 14],
  [42, 3, 15, 6],
  [46, -2, 17],
  [49, -6, 20],
  [58, -5, 21],
  [66, -10, 23],
  [75, -8, 26],
  [78, -3, 29],
  [85, -4, 30],
  [94, -10, 28],
  [66, 1, 24, 32],
  [71, 4, 26],
  [75, 8, 31],
  [82, 7, 33],
  [92, 8, 34],
  [98, 12, 36],
  [103, 10, 34],
  [110, 17, 36],
]
function rows(withLRUD = false) {
  const r = stations.map(([x, y, depth, parent], i) => {
    const from = parent ?? i - 1
    const [u, v, w] = stations[from] || [0, 0, 0]
    return {
      ...(withLRUD
        ? {
            profile: 'VERTICAL',
            lrud:
              i === 24
                ? [0, 0, 0, 0]
                : [
                    2.4 + 1.1 * Math.sin(i * 0.52),
                    2.6 + 1.3 * Math.cos(i * 0.72),
                    2.4 + 1.6 * Math.sin(i * 0.4),
                    1.7 + 0.8 * Math.cos(i * 0.44),
                  ].map((v) => Number(v.toFixed(2))),
          }
        : {}),
      id: i,
      from,
      type: i ? 'REAL' : 'START',
      depth,
      depthIn: -1,
      excluded: false,
      target: -1,
      az: ((Math.atan2(x - u, y - v) * 180) / Math.PI + 360) % 360,
      length: Math.hypot(x - u, y - v, depth - w),
      inclination: 0,
    }
  })
  r.push({ ...r[0], id: r.length, from: 27, target: 9, type: 'CLOSURE' })
  return r
}
function archive(withLRUD = false) {
  const keys = {
    ID: 'id',
    FromID: 'from',
    Depth: 'depth',
    DepthIn: 'depthIn',
    Type: 'type',
    Length: 'length',
    Azimut: 'az',
    ClosureToID: 'target',
    Inclination: 'inclination',
    Excluded: 'excluded',
  }
  const body = rows(withLRUD)
    .map(
      (r) =>
        '<SurveyData>' +
        Object.entries(keys)
          .map(([tag, k]) => '<' + tag + '>' + r[k] + '</' + tag + '>')
          .join('') +
        (withLRUD
          ? '<Profiletype>VERTICAL</Profiletype>' +
            ['Left', 'Right', 'Up', 'Down']
              .map(
                (name, i) => '<' + name + '>' + r.lrud[i] + '</' + name + '>',
              )
              .join('')
          : '') +
        '</SurveyData>',
    )
    .join('')
  const xml = Buffer.from(
    '<CaveFile><Data>' +
      body +
      '</Data><unit>m</unit><useMagneticAzimuth>true</useMagneticAzimuth></CaveFile>',
  )
  const zipped = deflateRawSync(xml)
  const local = Buffer.alloc(38),
    central = Buffer.alloc(54),
    end = Buffer.alloc(22)
  for (const [buf, offset, sig] of [
    [local, 0, 0x04034b50],
    [central, 2, 0x02014b50],
  ]) {
    buf.writeUInt32LE(sig)
    buf.writeUInt16LE(20, 4 + offset)
    buf.writeUInt16LE(8, 8 + offset)
    buf.writeUInt32LE(t.crc(xml), 14 + offset)
    buf.writeUInt32LE(zipped.length, 18 + offset)
    buf.writeUInt32LE(xml.length, 22 + offset)
    buf.writeUInt16LE(8, 26 + offset)
    buf.write('Data.xml', buf.length - 8)
  }
  end.writeUInt32LE(0x06054b50)
  end.writeUInt16LE(1, 8)
  end.writeUInt16LE(1, 10)
  end.writeUInt32LE(54, 12)
  end.writeUInt32LE(local.length + zipped.length, 16)
  return Buffer.concat([local, zipped, central, end])
}
if (require.main === module) {
  const s = process.argv.includes('--passage')
    ? require('./lrud').scene(t.solve(rows(true)).parts[0])
    : t.scene(t.solve(rows()).parts[0])
  s.evidence = 'fictional Lantern survey'
  console.log(JSON.stringify(s, null, 2))
}
module.exports = { archive, rows, stations }
