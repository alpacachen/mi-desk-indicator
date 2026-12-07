import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const [tools, assets, output, jsBlinkOutput] = process.argv.slice(2);
const watchfaceTools = resolve(tools, 'src/watchface');
const { toBgra, toRgb565 } = await import(join(watchfaceTools, 'band8.ts'));
const { checkWatchfaceV2, watchfaceFaceCount } = await import(join(watchfaceTools, 'check.ts'));
const { elementBlob, imageBlob, imageListBlob, numberWidgetBlob, packWatchface, SECTION, SOURCE, TARGET } =
  await import(join(watchfaceTools, 'format.ts'));

function read(name: string, width: number, height: number) {
  const data = readFileSync(join(assets, name + '.rgba'));
  assert.equal(data.length, width * height * 4);
  return { width, height, data };
}

const digitSources = [SOURCE.hourTens, SOURCE.hourOnes, SOURCE.minuteTens, SOURCE.minuteOnes];
const digitPositions = [48, 111, 199, 262];
const modes = ['awake', 'aod'];
const digitLists = modes.map((mode) =>
  // The firmware uses a separate image list for each time position.
  digitSources.map((_, position) => {
    const frames = Array.from({ length: 10 }, (_, n) => {
      const glyph = toBgra(read(`${mode}-${n}`, 82, 63));
      for (let i = 0; i < glyph.pixels.length; i += 4) {
        if (glyph.pixels[i + 3] !== 0) glyph.pixels[i] -= position;
      }
      return glyph;
    });
    return imageListBlob([...frames, frames[0]]);
  })
);

function robot(pose: string, id: string, name: string, blink = false) {
  const file = packWatchface({
    id,
    name,
    subVersion: blink ? 6 : 4,
    preview: imageBlob(toRgb565(read(`preview-${pose}`, 122, 310))),
    faces: modes.map((mode, index) => {
      const face: Record<number, Uint8Array[]> = {
        [SECTION.elements]: [
          elementBlob(TARGET.image, 0, 0, 0),
          ...digitPositions.map((y, index) => elementBlob(TARGET.widget, index, 192 - 56 - 82, y)),
        ],
        [SECTION.images]: [imageBlob(toRgb565(read(`${mode}-${pose}-base`, 192, 490)), false)],
        [SECTION.imageLists]: digitLists[index],
        [SECTION.widgets]: digitSources.map((source, sourceIndex) => numberWidgetBlob(source, sourceIndex)),
      };
      if (blink && mode === 'awake') {
        const open = toRgb565(read('eyes-open', 46, 80));
        const closed = toRgb565(read('eyes-closed', 46, 80));
        const binding = Buffer.alloc(48);
        binding.writeUInt32LE(0x02000001, 32);
        binding.writeUInt32LE(0x23721400, 40);
        binding.writeUInt32LE(0x05000000, 44);
        const source = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'robot_blink.js'));
        face[SECTION.elements].push(elementBlob(SECTION.actions, 0, 73, 342));
        face[SECTION.images].push(imageBlob(toBgra({ width: 46, height: 80, data: Buffer.alloc(46 * 80 * 4) }), false));
        face[SECTION.actions] = [binding];
        face[SECTION.apps] = [
          namedResource('pcob_inbin.js', source),
          namedResource('eyes-open.bin', jsImage(4, open.width, open.height, open.pixels)),
          namedResource('eyes-closed.bin', jsImage(4, closed.width, closed.height, closed.pixels)),
        ];
      }
      return face;
    }),
  });
  assert.equal(checkWatchfaceV2(file), null);
  assert.equal(watchfaceFaceCount(file), 2);
  return file;
}

// Band 8 game bindings contain a named JS resource and native image data.
function namedResource(name: string, data: Uint8Array) {
  const header = Buffer.alloc(20 + name.length);
  header.writeUIntLE(data.length, 0, 3);
  header[3] = name.length;
  header.write(name, 20, 'ascii');
  return Buffer.concat([header, data]);
}

function jsImage(format: number, width: number, height: number, pixels: Uint8Array) {
  const header = Buffer.alloc(4);
  header[0] = format;
  header.writeUIntLE((height << 13) | (width << 2), 1, 3);
  return Buffer.concat([header, pixels]);
}

if (jsBlinkOutput) {
  writeFileSync(jsBlinkOutput, robot('Happy', '167210104', 'Desk Light JS Blink', true));
  process.exit(0);
}

const manifest: Record<string, { id: string; name: string; filename: string; sha256: string }> = {};
for (const [state, pose, id] of [
  ['idle', 'Happy', '167210098'],
  ['working', 'Focus', '167210099'],
  ['attention', 'Frown', '167210100'],
]) {
  const name = `Desk Light ${pose}`;
  const filename = `Desk-Light-${pose}.bin`;
  const file = robot(pose, id, name);
  writeFileSync(join(output, filename), file);
  manifest[state] = { id, name, filename, sha256: createHash('sha256').update(file).digest('hex') };
}
writeFileSync(join(output, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
