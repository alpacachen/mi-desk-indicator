const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

test("the Band 8 animation callback closes and reopens the eyes", () => {
    const moves = [];
    const frames = [];
    const registered = [];
    const images = [];
    const script = readFileSync(join(__dirname, "../watchfaces/robot_blink.js"), "utf8");
    runInNewContext(script, {
        create_img: (...args) => {
            images.push(args);
            return 27;
        },
        create_obj_with_style: () => 42,
        EventMap: function (source, events, callback, enable) {
            this.source = source;
            this.events = events;
            this.callback = callback;
            this.enable = enable;
        },
        registerEvent: (entry) => registered.push(entry),
        set_obj_pos: () => {},
        refr_obj_pos: () => {},
        move_horizontal: (id, x, time) => moves.push([id, x, time]),
        set_img_src: (id, name) => frames.push([id, name]),
    });

    assert.equal(registered.length, 1);
    const event = registered[0];
    assert.equal(event.source, 0);
    assert.deepEqual(Array.from(event.events), [11]);
    assert.equal(event.enable, true);
    assert.deepEqual(images, [[0, "eyes-open.bin", 73, 342]]);
    assert.deepEqual(frames, []);

    event.callback(11);
    event.callback(11);
    assert.deepEqual(frames, [[27, "eyes-closed.bin"], [27, "eyes-open.bin"]]);
    assert.deepEqual(moves, [[42, -1000, 900], [42, -260, 160], [42, -3900, 3800]]);
});
