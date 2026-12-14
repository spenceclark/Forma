// Where each scene sits in the cut, in seconds. Every boundary falls on an even second: the music
// is 120 bpm, so each cut lands on a bar line. video/music.py follows the same boundaries; change
// one and change the other.
export const DURATION = 70;
export const SCENES = {
  open: [0, 6],
  blocks: [6, 10],
  ao: [10, 14],
  openui: [14, 18],
  diagram: [18, 22],
  database: [22, 26],
  definitions: [26, 30],
  describe: [30, 36],
  generate: [36, 40],
  finished: [40, 44],
  interact: [44, 50],
  save: [50, 54],
  off: [54, 58],
  still: [58, 66],
  closing: [66, 70],
};
/** Seconds of video the whole (accelerated) build is shown in. */
export const BUILD_RUN = 3.5;
