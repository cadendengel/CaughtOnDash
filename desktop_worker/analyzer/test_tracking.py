"""Tests for tracking.py, on synthetic boxes and clips only (no torch or YOLO)."""

import unittest

import tracking


def _car(x, y=50, w=40, h=30, conf=0.9, label='car'):
    return (label, conf, (x, y, x + w, y + h))


class TrackerTests(unittest.TestCase):
    def test_the_same_car_across_frames_is_one_track(self):
        tracker = tracking.Tracker()
        for i in range(5):
            tracker.update(i * 0.2, [_car(100 + 5 * i)])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]['id'], 1)
        self.assertEqual(tracks[0]['label'], 'car')
        self.assertEqual(len(tracks[0]['observations']), 5)
        self.assertTrue(tracks[0]['confirmed'])
        self.assertEqual(tracks[0]['observations'][1],
                         {'t_seconds': 0.2, 'bbox': [105.0, 50.0, 145.0, 80.0], 'confidence': 0.9})
        self.assertEqual(set(tracks[0]), {'id', 'label', 'observations', 'confirmed'})

    def test_different_labels_never_merge(self):
        tracker = tracking.Tracker()
        for i in range(3):
            tracker.update(i * 0.2, [_car(100), _car(100, label='truck')])
        tracks = tracker.tracks()
        self.assertEqual([t['label'] for t in tracks], ['car', 'truck'])
        self.assertEqual([len(t['observations']) for t in tracks], [3, 3])

    def test_far_apart_boxes_never_merge(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        # Shifted 25 px of 40: IoU = 15*30 / (2*1200 - 450) ~= 0.23, below 0.3.
        self.assertLess(tracking.iou((100, 50, 140, 80), (125, 50, 165, 80)), tracking.TRACK_MIN_IOU)
        tracker.update(0.2, [_car(125)])
        self.assertEqual([t['id'] for t in tracker.tracks()], [1, 2])

    def test_two_cars_in_one_frame_keep_their_own_tracks(self):
        tracker = tracking.Tracker()
        for i in range(4):
            # Listed in swapped order each frame: matching is by overlap, not position.
            frame = [_car(10 + 3 * i), _car(200 - 3 * i)]
            tracker.update(i * 0.2, frame if i % 2 == 0 else frame[::-1])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 2)
        self.assertEqual([t['observations'][-1]['bbox'][0] for t in tracks], [19.0, 191.0])

    def test_greedy_matching_takes_the_best_overlap_first(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        # Both overlap track 1; the closer one (IoU 0.78) wins, the other starts track 2.
        tracker.update(0.2, [_car(115), _car(105)])
        tracks = tracker.tracks()
        self.assertEqual(tracks[0]['observations'][-1]['bbox'][0], 105.0)
        self.assertEqual(tracks[1]['observations'][0]['bbox'][0], 115.0)

    def test_a_track_survives_two_missed_frames(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        tracker.update(0.2, [])
        tracker.update(0.4, [])
        tracker.update(0.6, [_car(102)])
        tracks = tracker.tracks()
        self.assertEqual(len(tracks), 1)
        self.assertEqual([o['t_seconds'] for o in tracks[0]['observations']], [0.0, 0.6])

    def test_a_track_closes_after_the_third_missed_frame(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        for t in (0.2, 0.4, 0.6):
            tracker.update(t, [])
        tracker.update(0.8, [_car(100)])
        self.assertEqual([t['id'] for t in tracker.tracks()], [1, 2])

    def test_a_miss_is_counted_while_other_objects_are_seen(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        for t in (0.2, 0.4, 0.6):
            tracker.update(t, [_car(300, label='person')])
        tracker.update(0.8, [_car(100)])
        self.assertEqual([t['label'] for t in tracker.tracks()], ['car', 'person', 'car'])

    def test_one_or_two_observations_are_not_confirmed(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100), _car(300)])
        tracker.update(0.2, [_car(100)])
        tracks = tracker.tracks()
        self.assertEqual([len(t['observations']) for t in tracks], [2, 1])
        self.assertEqual([t['confirmed'] for t in tracks], [False, False])

    def test_reset_closes_every_open_track(self):
        tracker = tracking.Tracker()
        tracker.update(0.0, [_car(100)])
        tracker.update(0.2, [_car(100)])
        tracker.reset()
        tracker.update(0.4, [_car(100)])
        tracks = tracker.tracks()
        self.assertEqual([t['id'] for t in tracks], [1, 2])
        self.assertEqual([len(t['observations']) for t in tracks], [2, 1])

    def test_iou_of_empty_boxes_is_zero(self):
        self.assertEqual(tracking.iou((5, 5, 5, 5), (5, 5, 5, 5)), 0.0)
        self.assertEqual(tracking.iou((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)


if __name__ == '__main__':
    unittest.main()
