(function () {
  var eyes = create_img(0, "eyes-open.bin", 73, 342);
  var timer = create_obj_with_style(0, 0, 0, 1, 1, 102, 0);
  var closed = false;

  function wait(milliseconds) {
    set_obj_pos(timer, -100, 200);
    refr_obj_pos(timer);
    move_horizontal(timer, -100 - milliseconds, milliseconds);
  }

  // Band 8 firmware 1.8.124 exposes movement completion through event.js.
  registerEvent(new EventMap(0, [11], function () {
    closed = !closed;
    set_img_src(eyes, closed ? "eyes-closed.bin" : "eyes-open.bin");
    wait(closed ? 160 : 3800);
  }, true));
  wait(900);
})();
