"""Tests for the analyzer's pure helpers.

Run with:  python -m unittest discover -s desktop_worker/analyzer

Deliberately stdlib unittest and deliberately model-free: frame selection,
summary wording and the dashcam heuristic are all decidable from plain data, so
these run on any host in milliseconds without torch, weights, or a video file.
"""

import unittest

import detection


def _detection(counts: dict, sampled: int, egomotion: dict | None = None) -> dict:
    """A detection result shaped like detect() returns."""
    return {
        'tags': sorted(counts, key=lambda label: (-counts[label], label)),
        'counts': counts,
        'frames_sampled': sampled,
        'egomotion': egomotion if egomotion is not None else _egomotion(0.0, 0.0),
    }


def _egomotion(radiality: float, pixels: float) -> dict:
    """An egomotion summary, as summarize_egomotion builds it."""
    return {
        'radiality': radiality,
        'pixels_per_frame': pixels,
        'pairs_measured': 12,
        'looks_like_driving': (
            radiality >= detection.EGOMOTION_MIN_RADIALITY
            and pixels >= detection.EGOMOTION_MIN_PIXELS),
    }


class FrameIndicesTests(unittest.TestCase):
    def test_samples_about_one_frame_per_second(self):
        # 10s at 30fps -> ~10 frames
        indices = detection.frame_indices(300, 30.0, sample_fps=1.0, max_frames=300)
        self.assertEqual(len(indices), 10)

    def test_spans_the_whole_video(self):
        indices = detection.frame_indices(300, 30.0, sample_fps=1.0, max_frames=300)
        self.assertEqual(indices[0], 0)
        self.assertEqual(indices[-1], 299)

    def test_cap_spreads_across_the_video_rather_than_truncating(self):
        # A long video must still be covered end to end, just more coarsely --
        # truncating would analyse only the opening minutes.
        indices = detection.frame_indices(100000, 30.0, sample_fps=1.0, max_frames=50)
        self.assertEqual(len(indices), 50)
        self.assertEqual(indices[0], 0)
        self.assertEqual(indices[-1], 99999)

    def test_handles_a_video_reporting_no_fps(self):
        self.assertTrue(detection.frame_indices(300, 0.0, 1.0, 300))

    def test_empty_video_yields_nothing(self):
        self.assertEqual(detection.frame_indices(0, 30.0, 1.0, 300), [])

    def test_single_frame_video(self):
        self.assertEqual(detection.frame_indices(1, 30.0, 1.0, 300), [0])


class OrientationTests(unittest.TestCase):
    def test_landscape_portrait_and_square(self):
        self.assertEqual(detection.orientation_of({'width': 1920, 'height': 1080}), 'landscape')
        self.assertEqual(detection.orientation_of({'width': 576, 'height': 1024}), 'portrait')
        self.assertEqual(detection.orientation_of({'width': 512, 'height': 512}), 'square')

    def test_missing_dimensions_are_unknown_not_guessed(self):
        self.assertEqual(detection.orientation_of({}), 'unknown')
        self.assertEqual(detection.orientation_of({'width': 0, 'height': 1080}), 'unknown')


class ClassifyFootageTests(unittest.TestCase):
    LANDSCAPE = {'width': 1920, 'height': 1080}
    PORTRAIT = {'width': 576, 'height': 1024}

    def test_road_objects_throughout_a_landscape_video_look_like_dashcam(self):
        # The real 'Sample Clip': car in every sampled frame, 1920x1080.
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({'car': 9, 'traffic light': 4, 'truck': 1}, 9))

        self.assertTrue(result['looks_like_dashcam'])
        self.assertEqual(result['orientation'], 'landscape')
        self.assertIn('car', result['road_classes_detected'])

    def test_a_teddy_bear_in_portrait_does_not(self):
        # The real 'Timmy Cheese': one non-road class, 576x1024.
        result = detection.classify_footage(
            self.PORTRAIT, _detection({'teddy bear': 12}, 12))

        self.assertFalse(result['looks_like_dashcam'])
        # Wording changed with detect-3.0: orientation is the hard gate, so it
        # is named, and the object evidence is kept alongside it.
        self.assertEqual(result['reason'], 'no road objects detected, but orientation is portrait')
        self.assertEqual(result['road_classes_detected'], [])

    def test_road_objects_in_portrait_are_refused(self):
        # A phone in a car mount. Real road footage, but not what we are
        # detecting, and being wrong here would mislabel someone's upload.
        result = detection.classify_footage(
            self.PORTRAIT, _detection({'car': 10}, 10))

        self.assertFalse(result['looks_like_dashcam'])
        self.assertIn('orientation is portrait', result['reason'])

    def test_a_glimpsed_car_is_not_a_road_scene(self):
        # One parked car in the background of a landscape video.
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({'car': 1, 'teddy bear': 9}, 10))

        self.assertFalse(result['looks_like_dashcam'])
        self.assertIn('intermittently', result['reason'])

    def test_people_alone_are_not_road_evidence(self):
        # 'person' appears in road footage and in everything else, so it must
        # not tip the balance on its own.
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({'person': 10}, 10))

        self.assertFalse(result['looks_like_dashcam'])
        self.assertEqual(result['road_classes_detected'], [])

    def test_nothing_detected_is_not_a_dashcam(self):
        result = detection.classify_footage(self.LANDSCAPE, _detection({}, 8))
        self.assertFalse(result['looks_like_dashcam'])


class SummarizeTests(unittest.TestCase):
    NOTHING = 'No recognisable objects were seen in this video.'
    LOW_LIGHT = 'The video was shot in low light.'
    LOW_CONTRAST = 'The video has low contrast, which fog, snow or an overcast sky can cause.'

    def test_the_facts_read_as_plain_sentences(self):
        found = _detection({'car': 120, 'traffic sign': 119, 'traffic light': 6, 'bus': 3}, 120)
        found['track_counts'] = {'car': 7, 'traffic sign': 4, 'traffic light': 1, 'bus': 1}

        self.assertEqual(
            detection.summarize(found),
            'Cars and traffic signs are in view throughout. '
            'A traffic light and a bus are in view briefly.')

    def test_does_not_call_everything_a_dashcam_clip(self):
        # It used to. A portrait video of a teddy bear was described as a
        # "576x1024 dashcam clip", which the analyzer had no basis to claim.
        summary = detection.summarize(_detection({'teddy bear': 12}, 12))
        self.assertEqual(summary, 'A teddy bear is in view throughout.')

    def test_names_only_the_four_leading_tags(self):
        found = _detection({'car': 10, 'truck': 10, 'bus': 10, 'person': 10, 'bicycle': 10}, 10)
        found['tags'] = ['car', 'truck', 'bus', 'person', 'bicycle']
        self.assertEqual(detection.summarize(found),
                         'A car, a truck, a bus and a person are in view throughout.')

    def test_low_light_and_low_contrast_are_plain_sentences(self):
        for condition, sentence in (('low light', self.LOW_LIGHT),
                                    ('low contrast', self.LOW_CONTRAST)):
            for counts, seen in (({'car': 8}, 'A car is in view throughout.'),
                                 ({}, self.NOTHING)):
                with self.subTest(condition=condition, counts=counts):
                    found = _detection(counts, 8)
                    found['appearance'] = {'conditions': [condition]}
                    self.assertEqual(detection.summarize(found), f'{seen} {sentence}')

    def test_says_so_when_nothing_was_detected(self):
        self.assertEqual(detection.summarize(_detection({}, 8)), self.NOTHING)

    def test_counts_without_a_tag_read_as_nothing_recognised(self):
        # No label had a confirmed track, so there are frame counts and no tags.
        found = _detection({'car': 6}, 10)
        found['tags'] = []
        self.assertEqual(detection.summarize(found), self.NOTHING)

    def test_qualifies_by_how_often_a_class_appeared(self):
        summary = detection.summarize(_detection({'car': 9, 'truck': 1}, 9))
        self.assertEqual(summary, 'A car is in view throughout. A truck is in view briefly.')


class ThroughoutTests(unittest.TestCase):
    def car(self, seen, sampled):
        found = _detection({'car': seen}, sampled)
        found['frames_requested'] = sampled
        found['track_counts'] = {'car': 1}
        return detection.summarize(found), detection.in_view(found)

    def test_missing_from_more_than_a_tenth_is_not_throughout(self):
        for seen in (64, 89):
            with self.subTest(seen=seen):
                summary, sentence = self.car(seen, 100)
                self.assertEqual(summary, 'There is a car in view.')
                self.assertEqual(sentence, summary)

    def test_seen_in_at_least_nine_tenths_is_throughout(self):
        for seen, sampled in ((9, 10), (90, 100), (10, 10)):
            with self.subTest(seen=seen, sampled=sampled):
                summary, sentence = self.car(seen, sampled)
                self.assertEqual(summary, 'A car is in view throughout.')
                self.assertEqual(sentence, summary)


class IsPartialTests(unittest.TestCase):
    def test_fewer_than_half_decoded_is_partial(self):
        self.assertTrue(detection.is_partial(1, 19))
        self.assertTrue(detection.is_partial(9, 19))

    def test_half_or_more_decoded_is_not_partial(self):
        self.assertFalse(detection.is_partial(10, 19))
        self.assertFalse(detection.is_partial(5, 10))

    def test_nothing_requested_or_missing_is_not_partial(self):
        self.assertFalse(detection.is_partial(0, 0))
        self.assertFalse(detection.is_partial(None, None))
        self.assertFalse(detection.is_partial(3, None))

    def test_empty_result_is_not_partial(self):
        self.assertIs(detection._empty_result('m.pt', 'cpu', 0.35, 0)['partial'], False)


class PartialSummaryTests(unittest.TestCase):
    SENTENCE = 'Only part of the file could be read, so it may be damaged or cut short.'

    def test_partial_result_is_not_called_throughout(self):
        found = _detection({'bicycle': 1, 'bus': 1}, 1)
        found['frames_requested'] = 19
        self.assertEqual(detection.summarize(found),
                         f'There is a bicycle and a bus in view. {self.SENTENCE}')

    def test_partial_flag_is_used_when_present(self):
        found = _detection({'car': 1}, 1)
        found['frames_requested'] = 19
        found['partial'] = False
        self.assertNotIn(self.SENTENCE, detection.summarize(found))

    def test_partial_result_with_nothing_detected_says_so(self):
        found = _detection({}, 2)
        found['frames_requested'] = 19
        self.assertEqual(
            detection.summarize(found),
            f'No recognisable objects were seen in this video. {self.SENTENCE}')

    def test_full_result_keeps_throughout_and_has_no_sentence(self):
        found = _detection({'car': 9}, 9)
        found['frames_requested'] = 9
        self.assertEqual(detection.summarize(found), 'A car is in view throughout.')

    def test_result_without_frames_requested_does_not_raise(self):
        self.assertEqual(detection.summarize(_detection({'car': 9}, 9)),
                         'A car is in view throughout.')

        found = _detection({'car': 9}, 9)
        found['frames_requested'] = None
        self.assertNotIn(self.SENTENCE, detection.summarize(found))


class BuildEventsTests(unittest.TestCase):
    """Events carry timestamps, so a wrong one sends a viewer to the wrong place.

    These are observations -- "a car was visible at 0:14" -- not incidents.
    Nothing here claims to know whether anything happened.
    """

    def test_an_event_marks_when_a_label_was_first_seen(self):
        events = detection.build_events(
            kept={'car': 3},
            appearances={'car': [4.0, 2.0, 9.5]},
            best_confidence={'car': 0.91},
            tags=['car'])

        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['timestamp_seconds'], 2.0)
        self.assertEqual(event['last_seen_seconds'], 9.5)
        self.assertEqual(event['label'], 'car')
        self.assertEqual(event['confidence'], 0.91)
        self.assertEqual(event['frames_seen'], 3)

    def test_events_are_ordered_by_time(self):
        events = detection.build_events(
            kept={'car': 1, 'person': 1, 'dog': 1},
            appearances={'car': [8.0], 'person': [1.5], 'dog': [4.0]},
            best_confidence={'car': 0.8, 'person': 0.7, 'dog': 0.6},
            tags=['car', 'person', 'dog'])

        self.assertEqual([e['label'] for e in events], ['person', 'dog', 'car'])

    def test_a_label_with_no_recorded_appearance_is_skipped(self):
        # Rather than emit an event at 0.0, which would point a viewer at the
        # start of the clip for something never actually located.
        events = detection.build_events(
            kept={'car': 2}, appearances={}, best_confidence={'car': 0.5}, tags=['car'])

        self.assertEqual(events, [])

    def test_only_kept_tags_become_events(self):
        # Labels discarded for appearing too rarely must not come back as events.
        events = detection.build_events(
            kept={'car': 5},
            appearances={'car': [1.0], 'toaster': [2.0]},
            best_confidence={'car': 0.9, 'toaster': 0.4},
            tags=['car'])

        self.assertEqual([e['label'] for e in events], ['car'])


class FrameSecondsTests(unittest.TestCase):
    def test_converts_a_frame_index_to_seconds(self):
        self.assertEqual(detection._frame_seconds(60, {'fps': 30.0}), 2.0)
        self.assertEqual(detection._frame_seconds(45, {'fps': 30.0}), 1.5)

    def test_a_missing_or_zero_fps_does_not_divide_by_zero(self):
        # Some containers report no frame rate. A timestamp of 0 is wrong but
        # harmless; a ZeroDivisionError would fail the whole analysis.
        self.assertEqual(detection._frame_seconds(60, {}), 0.0)
        self.assertEqual(detection._frame_seconds(60, {'fps': 0}), 0.0)


if __name__ == '__main__':
    unittest.main()


class SamplingFloorTests(unittest.TestCase):
    """Short clips need enough frames for the dashcam verdict to mean anything.

    At one frame a second a five-second clip is judged on four frames, so a
    single detection moves the road-object share by 25 points. A real
    night-time dashcam clip was classified "not dashcam" off one detection in
    four frames.
    """

    def test_a_short_clip_is_sampled_to_the_floor(self):
        # 5 seconds at 60fps: one per second would give 5.
        indices = detection.frame_indices(300, 60.0, 1.0, 300)
        self.assertGreaterEqual(len(indices), 7)

    def test_a_long_clip_is_unaffected(self):
        # 60 seconds already exceeds the floor from duration alone.
        indices = detection.frame_indices(1800, 30.0, 1.0, 300)
        self.assertEqual(len(indices), 60)

    def test_it_never_asks_for_more_frames_than_exist(self):
        # A 3-frame video cannot yield 8 samples.
        indices = detection.frame_indices(3, 30.0, 1.0, 300)
        self.assertLessEqual(len(indices), 3)
        self.assertTrue(all(0 <= i < 3 for i in indices))

    def test_max_frames_still_caps_the_floor(self):
        indices = detection.frame_indices(300, 60.0, 1.0, 2)
        self.assertLessEqual(len(indices), 2)


class ConfidenceDefaultTests(unittest.TestCase):
    def test_the_default_admits_low_light_detections(self):
        """Measured, not guessed.

        On a real night clip the model scored cars at 0.35-0.5; a 0.5 gate
        discarded them and the footage read as "not dashcam". The negative
        case -- a portrait video of a teddy bear -- reports zero road objects
        at this threshold, so the sensitivity does not invent road scenes.
        """
        self.assertEqual(detection.DEFAULT_CONFIDENCE, 0.35)


class EgomotionTests(unittest.TestCase):
    """The second signal, and the cases that made it necessary."""

    LANDSCAPE = {'width': 1920, 'height': 1080}
    PORTRAIT = {'width': 576, 'height': 1024}

    # Measured on real clips, so a threshold change has to face them.
    EMPTY_ROAD = _egomotion(0.96, 8.89)        # road-day-1: no objects at all
    SLOWER_EMPTY_ROAD = _egomotion(0.95, 3.70)  # road-day-2: the weaker of the two
    GRIDLOCK = _egomotion(0.16, 9.03)           # dusk-traffic: full of cars, barely radial
    DRONE = _egomotion(0.87, 1.67)              # aerial: radial, but far too slow
    SLOW_ZOOM = _egomotion(0.998, 0.48)         # synthetic: perfectly radial, barely moving
    WALKING = _egomotion(0.55, 1.16)

    def test_an_empty_road_is_dashcam_footage_on_motion_alone(self):
        """The failure this signal exists for: nothing to detect, clearly driving."""
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({}, 22, self.EMPTY_ROAD))

        self.assertTrue(result['looks_like_dashcam'])
        self.assertIn('camera moving with the road', result['reason'])

    def test_the_slower_empty_road_also_clears_the_bar(self):
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({}, 22, self.SLOWER_EMPTY_ROAD))

        self.assertTrue(result['looks_like_dashcam'])

    def test_gridlock_still_passes_on_objects_when_the_camera_is_not_moving(self):
        """Why the two signals are OR'd: requiring motion would break this."""
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({'car': 16}, 16, self.GRIDLOCK))

        self.assertTrue(result['looks_like_dashcam'])
        self.assertFalse(result['egomotion']['looks_like_driving'])

    def test_an_aerial_shot_is_radial_but_too_slow_to_count(self):
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({'car': 2}, 14, self.DRONE))

        self.assertFalse(result['looks_like_dashcam'])

    def test_a_slow_zoom_is_more_radial_than_any_dashcam_and_still_rejected(self):
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({}, 12, self.SLOW_ZOOM))

        self.assertFalse(result['looks_like_dashcam'])

    def test_walking_does_not_look_like_driving(self):
        result = detection.classify_footage(
            self.LANDSCAPE, _detection({}, 20, self.WALKING))

        self.assertFalse(result['looks_like_dashcam'])

    def test_portrait_is_rejected_however_convincing_the_motion(self):
        """Orientation stays a hard gate: a phone in a car mount is not a dashcam."""
        result = detection.classify_footage(
            self.PORTRAIT, _detection({}, 22, self.EMPTY_ROAD))

        self.assertFalse(result['looks_like_dashcam'])
        self.assertIn('portrait', result['reason'])

    def test_a_rear_facing_camera_scores_like_a_forward_one(self):
        """Radiality is unsigned: inward flow is a reversing or rear camera.

        Measured +0.974 forward and -0.975 on the same clip reversed, so
        scoring the sign would reject every rear-facing dashcam.
        """
        summary = detection.summarize_egomotion([(0.96, 8.0), (0.95, 8.2)])

        self.assertTrue(summary['looks_like_driving'])
        self.assertGreater(summary['radiality'], 0)

    def test_pairs_that_could_not_be_measured_are_ignored_not_counted_as_zero(self):
        """A few untrackable frames should not drag a clip below the threshold."""
        summary = detection.summarize_egomotion([None, (0.96, 8.0), None, (0.94, 7.5)])

        self.assertEqual(summary['pairs_measured'], 2)
        self.assertTrue(summary['looks_like_driving'])

    def test_no_measurable_pairs_is_not_driving(self):
        summary = detection.summarize_egomotion([None, None])

        self.assertFalse(summary['looks_like_driving'])
        self.assertEqual(summary['radiality'], 0.0)

    def test_a_missing_egomotion_block_does_not_break_the_verdict(self):
        """Older stored results have no egomotion key at all."""
        result = detection.classify_footage(self.LANDSCAPE, {'counts': {'car': 9}, 'frames_sampled': 9})

        self.assertTrue(result['looks_like_dashcam'])


class ConditionsTests(unittest.TestCase):
    """Visibility, which is how half the corpus is titled.

    Values are the medians measured on real clips, so a threshold change has to
    face the footage it was derived from.
    """

    NIGHT_BRIDGE = (16.6, 34.3, 227.7)      # "Bridge at night, heavy traffic"
    WRONG_WAY_NIGHT = (50.7, 42.2, 69.9)    # night by eye; the darkest "day" reading
    DUSK = (39.6, 37.0, 93.1)
    WHITEOUT = (107.9, 55.9, 31.2)          # "Whiteout conditions, zero visibility"
    ORDINARY_DAY = (99.2, 77.3, 154.9)      # "Stop-and-go traffic on Main"
    SNOW_BRIGHT = (119.8, 78.6, 61.5)       # bright snow, but plenty of contrast
    NEAREST_DAY = (83.3, 68.0, 71.8)        # the dimmest true daylight clip

    def _conditions(self, *frames):
        return detection.summarize_conditions(frames)['conditions']

    def test_a_night_clip_is_low_light(self):
        self.assertEqual(self._conditions(self.NIGHT_BRIDGE), ['low light'])

    def test_dusk_is_low_light_too(self):
        self.assertEqual(self._conditions(self.DUSK), ['low light'])

    def test_a_night_clip_full_of_streetlights_is_still_low_light(self):
        """The brightest night clip must not read as day: 50.7 against 83.3."""
        self.assertEqual(self._conditions(self.WRONG_WAY_NIGHT), ['low light'])

    def test_the_dimmest_daylight_clip_is_not_low_light(self):
        self.assertEqual(self._conditions(self.NEAREST_DAY), [])

    def test_whiteout_is_low_contrast(self):
        self.assertEqual(self._conditions(self.WHITEOUT), ['low contrast'])

    def test_overcast_is_low_contrast_and_not_called_fog(self):
        """The 2026-09-26 highway clip under a flat grey sky: bright, and at
        58.6 as washed out as the whiteout clip. It is low contrast; whether
        that is fog is not something this measures."""
        conditions = self._conditions((142.2, 58.6, 23.7))
        self.assertEqual(conditions, ['low contrast'])
        self.assertNotIn('fog', conditions)

    def test_bright_snow_with_contrast_is_not_low_contrast(self):
        """Brighter than the whiteout clip, but the detail is still there."""
        self.assertEqual(self._conditions(self.SNOW_BRIGHT), [])

    def test_ordinary_daylight_gets_no_condition(self):
        self.assertEqual(self._conditions(self.ORDINARY_DAY), [])

    def test_a_dark_clip_is_never_called_low_contrast(self):
        """Darkness lowers contrast on its own, which says nothing about fog."""
        self.assertNotIn('low contrast', self._conditions(self.NIGHT_BRIDGE))

    def test_the_median_decides_not_a_single_frame(self):
        """One tunnel, or one blast of headlights, must not relabel a clip."""
        day = self.ORDINARY_DAY
        conditions = self._conditions(day, day, self.NIGHT_BRIDGE, day, day)

        self.assertEqual(conditions, [])

    def test_no_frames_means_no_claim(self):
        summary = detection.summarize_conditions([])

        self.assertEqual(summary['conditions'], [])
        self.assertEqual(summary['brightness'], 0.0)


class LetterboxTests(unittest.TestCase):
    """Padding, which was making bright daylight read as night.

    Two clips are 1280x854 with the image in a 968x648 box. Whole-frame they
    measure 59 brightness and 54% near-black pixels; the content measures 109
    and 17%.
    """

    def test_no_box_leaves_a_frame_alone(self):
        frame = [[1, 2], [3, 4]]

        self.assertIs(detection.crop_to_content(frame, None), frame)

    def test_a_box_trims_to_the_content(self):
        import numpy as np

        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        box = {'x': 20, 'y': 10, 'width': 160, 'height': 80}

        cropped = detection.crop_to_content(frame, box)

        self.assertEqual(cropped.shape[:2], (80, 160))

    def test_orientation_prefers_the_content_over_the_container(self):
        """A padded landscape video must not be judged on its padded shape."""
        squarish = {'width': 1280, 'height': 854}
        detected = {'content_box': {'width': 968, 'height': 648}}

        self.assertEqual(detection.orientation_of(squarish, detected), 'landscape')

    def test_orientation_falls_back_to_the_container_when_unpadded(self):
        self.assertEqual(
            detection.orientation_of({'width': 576, 'height': 1024}, {}), 'portrait')

    def test_a_padded_portrait_video_is_still_portrait(self):
        """Cropping must not turn a phone video into a dashcam one."""
        detected = {'content_box': {'width': 500, 'height': 900}}

        self.assertEqual(
            detection.orientation_of({'width': 576, 'height': 1024}, detected), 'portrait')


def _track(label, times, confirmed=True, confidence=0.5):
    return {
        'id': 1, 'label': label, 'confirmed': confirmed,
        'observations': [{'t_seconds': t, 'bbox': [0, 0, 10, 10], 'confidence': confidence}
                         for t in times],
    }


def _tracked(*tracks):
    return {'available': True, 'tracks': list(tracks)}


def _result_with_events(counts, sampled=10, events=None):
    result = _detection(counts, sampled)
    result['events'] = events if events is not None else [
        {'timestamp_seconds': 2.0, 'label': label, 'description': f'{label} first seen',
         'confidence': 0.6, 'frames_seen': n, 'last_seen_seconds': 8.0}
        for label, n in counts.items()]
    result['confidence'] = {label: 0.6 for label in counts}
    return result


class ApplyTrackTagsTests(unittest.TestCase):
    def test_a_one_frame_false_positive_is_no_longer_a_tag(self):
        result = _result_with_events({'car': 6, 'truck': 1})
        tracks = _tracked(
            _track('car', [1.0, 1.2, 1.4]),
            _track('truck', [3.0], confirmed=False))

        tagged = detection.apply_track_tags(result, tracks)

        self.assertEqual(tagged['tags'], ['car'])
        self.assertEqual([e['label'] for e in tagged['events']], ['car'])
        self.assertEqual(tagged['tag_basis'], 'tracks')

    def test_a_brief_real_vehicle_becomes_a_tag(self):
        result = _result_with_events({'car': 6})
        tracks = _tracked(
            _track('car', [1.0, 1.2, 1.4]),
            _track('bus', [4.4, 4.6, 4.8], confidence=0.8))

        tagged = detection.apply_track_tags(result, tracks)

        self.assertIn('bus', tagged['tags'])
        self.assertEqual(tagged['track_counts'], {'car': 1, 'bus': 1})
        bus = next(e for e in tagged['events'] if e['label'] == 'bus')
        self.assertEqual(bus['frames_seen'], 0)
        self.assertEqual(bus['timestamp_seconds'], 4.4)
        self.assertEqual(bus['last_seen_seconds'], 4.8)
        self.assertEqual(bus['confidence'], 0.8)
        self.assertNotIn('bus', tagged['counts'])

    def test_tags_are_ordered_by_confirmed_track_count(self):
        tracks = _tracked(
            _track('truck', [1.0, 1.2, 1.4]),
            _track('car', [1.0, 1.2, 1.4]), _track('car', [2.0, 2.2, 2.4]),
            _track('car', [3.0, 3.2, 3.4]),
            _track('bus', [5.0, 5.2, 5.4]))

        tagged = detection.apply_track_tags(_result_with_events({}), tracks)

        self.assertEqual(tagged['tags'], ['car', 'bus', 'truck'])
        self.assertEqual(tagged['track_counts'], {'car': 3, 'bus': 1, 'truck': 1})

    def test_events_merge_both_sources(self):
        result = _result_with_events({'car': 6})
        tracks = _tracked(_track('car', [0.4, 0.6, 9.0], confidence=0.9))

        event = detection.apply_track_tags(result, tracks)['events'][0]

        self.assertEqual(event['timestamp_seconds'], 0.4)
        self.assertEqual(event['last_seen_seconds'], 9.0)
        self.assertEqual(event['frames_seen'], 6)
        self.assertEqual(event['confidence'], 0.9)

    def test_events_are_sorted_like_build_events(self):
        tracks = _tracked(
            _track('car', [5.0, 5.2, 5.4]), _track('bus', [1.0, 1.2, 1.4]))
        tagged = detection.apply_track_tags(_result_with_events({}), tracks)
        self.assertEqual([e['label'] for e in tagged['events']], ['bus', 'car'])

    def test_without_tracking_the_frame_share_rule_decides(self):
        result = _result_with_events({'car': 6, 'truck': 1})
        for tracks in (None, {'available': False, 'skipped': True}):
            tagged = detection.apply_track_tags(result, tracks)
            self.assertEqual(tagged['tags'], result['tags'])
            self.assertEqual(tagged['events'], result['events'])
            self.assertEqual(tagged['counts'], result['counts'])
            self.assertEqual(tagged['tag_basis'], 'frame_share')
            self.assertNotIn('track_counts', tagged)
        self.assertNotIn('tag_basis', result)

    def test_the_dashcam_verdict_does_not_move(self):
        metadata = {'width': 1920, 'height': 1080}
        result = _detection({'car': 6}, 10)
        before = detection.classify_footage(metadata, result)

        tagged = detection.apply_track_tags(result, _tracked())
        after = detection.classify_footage(metadata, tagged)

        self.assertEqual(tagged['tags'], [])
        self.assertEqual(tagged['counts'], {'car': 6})
        self.assertEqual(after['looks_like_dashcam'], before['looks_like_dashcam'])
        self.assertEqual(after['strongest_road_class_share'], before['strongest_road_class_share'])

    def test_a_result_without_events_does_not_raise(self):
        tagged = detection.apply_track_tags(
            _detection({'car': 6}, 10), _tracked(_track('car', [1.0, 1.2, 1.4])))
        self.assertEqual(tagged['events'][0]['frames_seen'], 6)

    def test_summarize_handles_a_tag_missing_from_counts(self):
        found = _detection({}, 10)
        found['tags'] = ['bus']
        self.assertEqual(detection.summarize(found), 'A bus is in view briefly.')


# --- Batched detection through frames.scan (FAC-454) -------------------------
#
# A fake model stands in for YOLO, so none of this imports torch or ultralytics.

import contextlib
import io
import math
import os
import shutil
import sys
import tempfile
import types
from collections import defaultdict
from unittest import mock

import cv2
import numpy as np

import frames
from test_frames import _recording

_BAR = 12   # black letterbox rows above and below the picture


def _alternating_clip(path: str, seconds: int = 40, fps: float = 10.0, size=(160, 120)):
    """A panning texture, letterboxed, bright on even seconds and dark on odd ones."""
    width, height = size
    rng = np.random.default_rng(7)
    texture = cv2.GaussianBlur(rng.integers(0, 255, (height, width + 600), dtype=np.uint8), (0, 0), 1.5)
    texture = cv2.normalize(texture, None, 0, 60, cv2.NORM_MINMAX).astype(np.uint8)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'MJPG'), fps, size)
    for index in range(int(seconds * fps)):
        base = 170 if (index // int(fps)) % 2 == 0 else 30
        x = index % 600
        picture = texture[_BAR:height - _BAR, x:x + width] + np.uint8(base)
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[_BAR:height - _BAR] = picture[:, :, None]
        writer.write(frame)
    writer.release()


class _Box:
    def __init__(self, cls, conf):
        self.cls, self.conf = cls, conf


class _Prediction:
    names = {0: 'car', 1: 'person', 2: 'bike'}   # 'bike' is aliased

    def __init__(self, boxes):
        self.boxes = boxes


class _FrameModel:
    """Sees a 'car' in a bright frame and a 'person' in a dark one, with a
    confidence that depends on the frame; records every predict call."""

    def __init__(self):
        self.calls = []   # (number of frames, keyword arguments)

    def predict(self, frames, **kwargs):
        if isinstance(frames, np.ndarray):   # the old per-frame call
            frames = [frames]
        self.calls.append((len(frames), kwargs))
        out = []
        for frame in frames:
            mean = float(frame.mean())
            score = round(0.4 + (mean % 50) / 100, 4)
            out.append(_Prediction([_Box(0 if mean > 128 else 1, score)]))
        return out


def _old_detect(video_path, metadata, model, device, *, confidence=detection.DEFAULT_CONFIDENCE,
                sample_fps=detection.DEFAULT_SAMPLE_FPS, max_frames=detection.DEFAULT_MAX_FRAMES):
    """The seek-per-sample, one-frame-per-predict loop of detection.detect before FAC-454."""
    d = detection
    indices = d.frame_indices(metadata.get('frame_count', 0), metadata.get('fps', 0.0), sample_fps, max_frames)
    capture = cv2.VideoCapture(video_path)
    content_area = d.content_box(capture, indices)
    frames_with_class, best_confidence = defaultdict(int), defaultdict(float)
    appearances, egomotion_pairs, appearances_seen = defaultdict(list), [], []
    sampled = 0
    try:
        for index in indices:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if not ok:
                continue
            ok_next, next_frame = capture.read()
            frame = d.crop_to_content(frame, content_area)
            appearances_seen.append(d.frame_appearance(frame))
            if ok_next:
                egomotion_pairs.append(d.frame_pair_radiality(frame, d.crop_to_content(next_frame, content_area)))
            sampled += 1
            seen_in_frame = set()
            for prediction in model.predict(frame, conf=confidence, device=device, verbose=False):
                for box in prediction.boxes:
                    raw = prediction.names[int(box.cls)]
                    label = d.CLASS_ALIASES.get(raw, raw)
                    seen_in_frame.add(label)
                    best_confidence[label] = max(best_confidence[label], float(box.conf))
            for label in seen_in_frame:
                frames_with_class[label] += 1
                appearances[label].append(d._frame_seconds(index, metadata))
    finally:
        capture.release()
    threshold = max(1, math.ceil(sampled * d.MIN_FRAME_SHARE))
    kept = {label: count for label, count in frames_with_class.items() if count >= threshold}
    tags = sorted(kept, key=lambda label: (-kept[label], label))
    return {
        'tags': tags,
        'events': d.build_events(kept, appearances, best_confidence, tags),
        'counts': {label: kept[label] for label in tags},
        'confidence': {label: round(best_confidence[label], 3) for label in tags},
        'discarded': sorted(set(frames_with_class) - set(kept)),
        'egomotion': d.summarize_egomotion(egomotion_pairs),
        'appearance': d.summarize_conditions(appearances_seen),
        'content_box': content_area,
        'frames_sampled': sampled,
        'frames_requested': len(indices),
        'partial': d.is_partial(sampled, len(indices)),
        'model': os.path.basename(d.DEFAULT_MODEL),
        'device': device,
        'confidence_threshold': confidence,
    }


_RealCapture = cv2.VideoCapture


class _UndecodableCapture:
    """A capture that opens and grabs, but whose frames never decode."""

    def __init__(self, *args):
        self._capture = _RealCapture(*args)

    def read(self, *args):
        self._capture.read()
        return False, None

    def retrieve(self, *args):
        return False, None

    def __getattr__(self, name):
        return getattr(self._capture, name)


class BatchedDetectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.mkdtemp()
        cls.path = os.path.join(cls.directory, 'alternating.avi')
        _alternating_clip(cls.path)
        cls.metadata = {'fps': 10.0, 'frame_count': 400}
        cls.short = os.path.join(cls.directory, 'short.avi')
        _alternating_clip(cls.short, seconds=1, fps=8.0)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.directory, ignore_errors=True)

    def _detect(self, model=None, device='cpu', path=None, metadata=None, **kwargs):
        with mock.patch.object(detection, 'load_model', side_effect=AssertionError('load_model called')):
            return detection.detect(
                path or self.path, metadata or self.metadata,
                model=model or _FrameModel(), device=device, **kwargs)

    # AC-1
    def test_forty_samples_are_predicted_in_batches_of_16_16_and_8(self):
        model = _FrameModel()
        result = self._detect(model)

        self.assertEqual([size for size, _ in model.calls], [16, 16, 8])
        self.assertEqual(detection.BATCH_SIZE, 16)
        self.assertEqual(result['batch_size'], 16)
        self.assertEqual(result['frames_sampled'], 40)
        for _, kwargs in model.calls:
            self.assertEqual(kwargs['conf'], detection.DEFAULT_CONFIDENCE)
            self.assertEqual(kwargs['device'], 'cpu')
            self.assertIs(kwargs['verbose'], False)

    # AC-2
    def test_half_precision_on_cuda_only(self):
        for device, half in (('cuda', True), ('cpu', False), ('mps', False)):
            with self.subTest(device=device):
                model = _FrameModel()
                result = self._detect(model, device=device)
                self.assertIs(result['half'], half)
                self.assertEqual(result['device'], device)
                self.assertTrue(model.calls)
                for _, kwargs in model.calls:
                    self.assertIs(kwargs['half'], half)
                    self.assertEqual(kwargs['device'], device)

    def test_every_batch_predicts_at_the_models_imgsz(self):
        model = _FrameModel()
        model._analyzer_imgsz = 1280
        plain = _FrameModel()
        result = self._detect(model)

        self.assertEqual([size for size, _ in model.calls], [16, 16, 8])
        for _, kwargs in model.calls:
            self.assertEqual(kwargs['imgsz'], 1280)
            self.assertEqual(kwargs['conf'], detection.DEFAULT_CONFIDENCE)
            self.assertEqual(kwargs['device'], 'cpu')
            self.assertIs(kwargs['half'], False)
            self.assertIs(kwargs['verbose'], False)
        # The size changes nothing else: same result as a model without it.
        self.assertEqual(result['events'], self._detect(plain)['events'])

    def test_a_model_without_an_imgsz_gets_no_imgsz(self):
        model = _FrameModel()
        self._detect(model)
        self.assertTrue(model.calls)
        for _, kwargs in model.calls:
            self.assertNotIn('imgsz', kwargs)
            self.assertEqual(set(kwargs), {'conf', 'device', 'half', 'verbose'})

    # AC-3
    def test_batching_does_not_change_the_result(self):
        batched = self._detect()
        with mock.patch.object(detection, 'BATCH_SIZE', 1):
            model = _FrameModel()
            single = self._detect(model)
        self.assertEqual([size for size, _ in model.calls], [1] * 40)
        self.assertEqual(single.pop('batch_size'), 1)
        self.assertEqual(batched.pop('batch_size'), 16)
        self.assertEqual(batched, single)

    def test_batching_matches_the_seek_per_frame_loop_it_replaced(self):
        new = self._detect()
        old = _old_detect(self.path, self.metadata, _FrameModel(), 'cpu')
        for key in ('batch_size', 'half'):
            new.pop(key)
        self.assertEqual(new, old)
        # The clip is letterboxed and moving, so the crop and the pairs are real.
        self.assertEqual(new['content_box']['y'], _BAR)
        self.assertGreater(new['egomotion']['pairs_measured'], 0)

    def test_each_label_lands_on_its_own_frames_and_times(self):
        result = self._detect()
        indices = detection.frame_indices(400, 10.0, 1.0, detection.DEFAULT_MAX_FRAMES)
        bright = [round(i / 10.0, 2) for i in indices if (i // 10) % 2 == 0]
        dark = [round(i / 10.0, 2) for i in indices if (i // 10) % 2 == 1]
        self.assertEqual(result['counts'], {'car': len(bright), 'person': len(dark)})
        events = {event['label']: event for event in result['events']}
        self.assertEqual(events['car']['timestamp_seconds'], min(bright))
        self.assertEqual(events['car']['last_seen_seconds'], max(bright))
        self.assertEqual(events['person']['timestamp_seconds'], min(dark))
        self.assertEqual(events['person']['last_seen_seconds'], max(dark))

    def test_a_short_clip_with_adjacent_samples_matches_the_old_loop(self):
        """On an 8-frame clip every frame is sampled, and each is also the last one's neighbour."""
        metadata = {'fps': 8.0, 'frame_count': 8}
        new = self._detect(path=self.short, metadata=metadata)
        old = _old_detect(self.short, metadata, _FrameModel(), 'cpu')
        for key in ('batch_size', 'half'):
            new.pop(key)
        self.assertEqual(new['frames_sampled'], 8)
        self.assertEqual(new, old)

    def test_a_model_returning_the_wrong_number_of_results_is_an_error(self):
        class Short(_FrameModel):
            def predict(self, frames, **kwargs):
                return super().predict(frames, **kwargs)[:-1]

        with self.assertRaises(RuntimeError):
            self._detect(Short())

    # AC-4
    def test_only_the_content_box_seeks_and_a_given_model_is_not_reloaded(self):
        with _recording() as made:
            self._detect()
        self.assertLessEqual(sum(capture.set_calls for capture in made), 5)
        scanned = [capture for capture in made if capture.during_scan]
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0].set_calls, 0)

    def test_without_a_model_it_loads_one(self):
        model = _FrameModel()
        with mock.patch.object(detection, 'load_model', return_value=(model, 'cpu')) as load:
            result = detection.detect(self.path, self.metadata, model_name='x/weights.pt')
        load.assert_called_once_with('x/weights.pt')
        self.assertEqual(result['model'], 'weights.pt')
        self.assertEqual(result['device'], 'cpu')
        self.assertEqual(len(model.calls), 3)

    def test_the_result_names_the_weights_that_were_loaded(self):
        model = _FrameModel()
        model._analyzer_weights = 'detect-2.0.gpu.trt10.9.0.engine'
        result = self._detect(model)
        self.assertEqual(result['model'], 'detect-2.0.gpu.trt10.9.0.engine')

    # AC-5
    def test_an_overstated_frame_count_gives_a_partial_result(self):
        progress = []
        result = self._detect(metadata={'fps': 10.0, 'frame_count': 1600}, on_progress=progress.append)
        self.assertIs(result['partial'], True)
        self.assertGreater(result['frames_sampled'], 0)
        self.assertEqual(progress[-1], 100)
        self.assertEqual(progress, sorted(set(progress)))

    def test_frames_that_cannot_be_decoded_raise(self):
        with mock.patch('cv2.VideoCapture', _UndecodableCapture):
            with self.assertRaisesRegex(
                    RuntimeError, r'^Could not read any frames from the video for detection\.$'):
                self._detect()

    def test_no_frames_gives_the_empty_result(self):
        model = _FrameModel()
        result = self._detect(model, metadata={'fps': 10.0, 'frame_count': 0})
        self.assertEqual(result, detection._empty_result(detection.DEFAULT_MODEL, 'cpu', detection.DEFAULT_CONFIDENCE, 0))
        self.assertEqual(result['frames_requested'], 0)
        self.assertEqual(model.calls, [])

    # Requirement 5
    def test_progress_rises_and_ends_at_100(self):
        progress = []
        self._detect(on_progress=progress.append)
        self.assertTrue(progress)
        self.assertEqual(progress, sorted(set(progress)))   # strictly increasing
        self.assertEqual(progress[-1], 100)
        self.assertLessEqual(max(progress[:-1]), 99)


class _FakeYolo:
    """Stands in for ultralytics.YOLO; records constructions and exports."""

    built = []
    exports = []

    def __init__(self, path, task=None):
        self.path = path
        self.task = task
        self.overrides = {'imgsz': 1280}
        _FakeYolo.built.append(path)

    def export(self, **kwargs):
        _FakeYolo.exports.append(kwargs)
        out = os.path.splitext(self.path)[0] + '.engine'
        with open(out, 'w') as handle:
            handle.write('engine')
        return out


class _FakeTorch:
    class cuda:
        @staticmethod
        def get_device_name(index):
            return 'NVIDIA GeForce RTX 5070 Ti'


class LoadModelTensorRTTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.weights = os.path.join(self.dir, 'detect-2.0.pt')
        with open(self.weights, 'w') as handle:
            handle.write('weights')
        self.engine = os.path.join(
            self.dir, 'detect-2.0.nvidia-geforce-rtx-5070-ti.trt10.9.0.engine')
        _FakeYolo.built = []
        _FakeYolo.exports = []

    def _load(self, env=None, device='cuda', tensorrt='10.9.0'):
        modules = {'ultralytics': types.SimpleNamespace(YOLO=_FakeYolo), 'torch': _FakeTorch}
        if tensorrt is not None:
            modules['tensorrt'] = types.SimpleNamespace(__version__=tensorrt)
        else:
            modules['tensorrt'] = None   # import raises ImportError
        stderr = io.StringIO()
        with mock.patch.dict(sys.modules, modules), \
                mock.patch.dict(os.environ, env or {}, clear=False), \
                mock.patch.object(detection, 'resolve_device', return_value=device), \
                contextlib.redirect_stderr(stderr):
            if env is None:
                os.environ.pop('ANALYZER_TENSORRT', None)
            result = detection.load_model(self.weights)
        return result, stderr.getvalue()

    # AC-1
    def test_off_by_default_never_imports_tensorrt_or_exports(self):
        (model, device), err = self._load(tensorrt=None)
        self.assertEqual(_FakeYolo.built, [self.weights])
        self.assertEqual(_FakeYolo.exports, [])
        self.assertEqual((device, err), ('cuda', ''))
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(model._analyzer_imgsz, 1280)

    def test_a_value_other_than_1_is_off(self):
        self._load({'ANALYZER_TENSORRT': 'true'})
        self.assertEqual(_FakeYolo.exports, [])

    def test_without_cuda_it_is_off_even_when_set(self):
        (model, device), err = self._load({'ANALYZER_TENSORRT': '1'}, device='cpu', tensorrt=None)
        self.assertEqual(_FakeYolo.built, [self.weights])
        self.assertEqual(_FakeYolo.exports, [])
        self.assertEqual((device, err), ('cpu', ''))

    # AC-2
    def test_the_engine_is_built_once_then_reused(self):
        (model, device), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(len(_FakeYolo.exports), 1)
        self.assertEqual(_FakeYolo.exports[0], {
            'format': 'engine', 'half': True, 'dynamic': True,
            'batch': 16, 'imgsz': 1280})
        self.assertEqual(model.path, self.engine)
        self.assertEqual(model.task, 'detect')
        self.assertEqual(model._analyzer_imgsz, 1280)
        self.assertEqual((device, err), ('cuda', ''))
        self.assertTrue(os.path.exists(self.engine))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'detect-2.0.engine')))

        _FakeYolo.built = []
        (model, device), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(len(_FakeYolo.exports), 1)
        # The imgsz is read from the .pt checkpoint, not from the engine.
        self.assertEqual(_FakeYolo.built, [self.weights, self.engine])
        self.assertEqual(model.path, self.engine)
        self.assertEqual(model._analyzer_imgsz, 1280)
        self.assertEqual(device, 'cuda')

    def test_another_tensorrt_version_builds_its_own_engine(self):
        self._load({'ANALYZER_TENSORRT': '1'})
        (model, _), _ = self._load({'ANALYZER_TENSORRT': '1'}, tensorrt='10.10.1')
        self.assertEqual(len(_FakeYolo.exports), 2)
        self.assertTrue(model.path.endswith('.trt10.10.1.engine'))

    def test_metadata_records_the_engine_name(self):
        (model, _), _ = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(model._analyzer_weights, os.path.basename(self.engine))
        (model, _), _ = self._load()
        self.assertEqual(model._analyzer_weights, 'detect-2.0.pt')

    # AC-3
    def test_missing_tensorrt_falls_back_with_one_stderr_line(self):
        (model, device), err = self._load({'ANALYZER_TENSORRT': '1'}, tensorrt=None)
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(model._analyzer_imgsz, 1280)
        self.assertEqual(_FakeYolo.built, [self.weights])
        self.assertEqual(device, 'cuda')
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('TensorRT engine unavailable: '))
        self.assertTrue(lines[0].endswith('; using detect-2.0.pt'))

    def test_a_failing_export_falls_back(self):
        def boom(self, **kwargs):
            raise RuntimeError('out of memory')
        with mock.patch.object(_FakeYolo, 'export', boom):
            (model, device), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(model._analyzer_imgsz, 1280)
        self.assertEqual(device, 'cuda')
        self.assertEqual(
            err, 'TensorRT engine unavailable: out of memory; using detect-2.0.pt\n')
        self.assertFalse(os.path.exists(self.engine))

    def test_a_failing_engine_load_falls_back(self):
        with open(self.engine, 'w') as handle:
            handle.write('corrupt')
        real_init = _FakeYolo.__init__

        def init(self, path, task=None):
            if path.endswith('.engine'):
                raise RuntimeError('bad engine')
            real_init(self, path, task)
        with mock.patch.object(_FakeYolo, '__init__', init):
            (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(model._analyzer_imgsz, 1280)
        self.assertEqual(model._analyzer_weights, 'detect-2.0.pt')
        self.assertIn('bad engine', err)

    def test_a_checkpoint_without_imgsz_falls_back_without_exporting(self):
        real_init = _FakeYolo.__init__

        def init(self, path, task=None):
            real_init(self, path, task)
            self.overrides = {}
        with mock.patch.object(_FakeYolo, '__init__', init):
            (model, device), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(_FakeYolo.exports, [])
        self.assertFalse(model._analyzer_imgsz)
        self.assertEqual(detection.predict_imgsz(model), {})
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('TensorRT engine unavailable: '))
        self.assertTrue(lines[0].endswith('; using detect-2.0.pt'))

    def test_the_imgsz_falls_back_to_the_model_args(self):
        real_init = _FakeYolo.__init__

        def init(self, path, task=None):
            real_init(self, path, task)
            self.overrides = {}
            self.model = types.SimpleNamespace(args={'imgsz': 960})
        with mock.patch.object(_FakeYolo, '__init__', init):
            (model, _), _ = self._load()
        self.assertEqual(model._analyzer_imgsz, 960)

    def test_missing_weights_still_raise(self):
        os.remove(self.weights)
        with self.assertRaises(RuntimeError):
            self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(_FakeYolo.exports, [])

    # Failed-build marker
    def _failing_export(self):
        def boom(self, **kwargs):
            _FakeYolo.exports.append(kwargs)
            raise RuntimeError('out of memory')
        return mock.patch.object(_FakeYolo, 'export', boom)

    def _failed_files(self):
        return [name for name in os.listdir(self.dir) if name.endswith('.failed')]

    def test_a_failed_build_writes_the_marker_with_the_reason(self):
        with self._failing_export():
            (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(
            err, 'TensorRT engine unavailable: out of memory; using detect-2.0.pt\n')
        self.assertFalse(os.path.exists(self.engine))
        with open(self.engine + '.failed') as handle:
            self.assertEqual(handle.read(), 'out of memory')

    def test_the_marker_holds_a_one_line_reason(self):
        def boom(self, **kwargs):
            raise RuntimeError('line one\n  line two')
        with mock.patch.object(_FakeYolo, 'export', boom):
            self._load({'ANALYZER_TENSORRT': '1'})
        with open(self.engine + '.failed') as handle:
            self.assertEqual(handle.read(), 'line one line two')

    def test_a_missing_imgsz_also_writes_the_marker(self):
        def init(self, path, task=None):
            self.path = path
            self.task = task
            self.overrides = {}
            self.model = types.SimpleNamespace(args={})
            _FakeYolo.built.append(path)
        with mock.patch.object(_FakeYolo, '__init__', init):
            self._load({'ANALYZER_TENSORRT': '1'})
        with open(self.engine + '.failed') as handle:
            self.assertIn('imgsz', handle.read())

    def test_a_later_load_skips_the_build_when_the_marker_exists(self):
        with self._failing_export():
            self._load({'ANALYZER_TENSORRT': '1'})
            _FakeYolo.built = []
            (model, device), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(len(_FakeYolo.exports), 1)
        self.assertEqual(_FakeYolo.built, [self.weights])
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(device, 'cuda')
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith('TensorRT engine unavailable: '))
        self.assertIn('out of memory', lines[0])
        self.assertIn(os.path.basename(self.engine) + '.failed', lines[0])
        self.assertTrue(lines[0].endswith('; using detect-2.0.pt'))

    def test_deleting_the_marker_allows_one_new_attempt(self):
        with self._failing_export():
            self._load({'ANALYZER_TENSORRT': '1'})
            os.remove(self.engine + '.failed')
            self._load({'ANALYZER_TENSORRT': '1'})
            self.assertEqual(len(_FakeYolo.exports), 2)
            self._load({'ANALYZER_TENSORRT': '1'})
            self.assertEqual(len(_FakeYolo.exports), 2)
        os.remove(self.engine + '.failed')
        (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(len(_FakeYolo.exports), 3)
        self.assertEqual(model.path, self.engine)
        self.assertEqual(err, '')

    def test_another_tensorrt_version_ignores_the_marker_and_has_its_own(self):
        with self._failing_export():
            self._load({'ANALYZER_TENSORRT': '1'})
            self._load({'ANALYZER_TENSORRT': '1'}, tensorrt='10.10.1')
        self.assertEqual(len(_FakeYolo.exports), 2)
        self.assertEqual(
            set(self._failed_files()),
            {os.path.basename(self.engine) + '.failed',
             os.path.basename(self.engine).replace('trt10.9.0', 'trt10.10.1') + '.failed'})
        (model, _), _ = self._load({'ANALYZER_TENSORRT': '1'}, tensorrt='10.11.0')
        self.assertEqual(len(_FakeYolo.exports), 3)
        self.assertTrue(model.path.endswith('.trt10.11.0.engine'))

    def test_an_existing_engine_wins_over_the_marker(self):
        for path, text in ((self.engine, 'engine'), (self.engine + '.failed', 'out of memory')):
            with open(path, 'w') as handle:
                handle.write(text)
        (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(model.path, self.engine)
        self.assertEqual(_FakeYolo.exports, [])
        self.assertEqual(err, '')

    def test_a_marker_write_failure_never_fails_the_job(self):
        real_open = open

        def fake_open(path, *args, **kwargs):
            if str(path).endswith('.failed'):
                raise OSError('read-only')
            return real_open(path, *args, **kwargs)
        with self._failing_export(), mock.patch('builtins.open', fake_open):
            (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(
            err, 'TensorRT engine unavailable: out of memory; using detect-2.0.pt\n')
        self.assertEqual(self._failed_files(), [])

    def test_an_empty_marker_still_skips_the_build_with_unknown_reason(self):
        with open(self.engine + '.failed', 'w'):
            pass
        (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(_FakeYolo.exports, [])
        self.assertEqual(_FakeYolo.built, [self.weights])
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn('unknown', err)

    def test_an_unreadable_marker_still_skips_the_build(self):
        with open(self.engine + '.failed', 'wb') as handle:
            handle.write(b'\xff\xfe\x00bad')
        (model, _), err = self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(_FakeYolo.exports, [])
        self.assertTrue(model.path.endswith('detect-2.0.pt'))
        self.assertEqual(len(err.splitlines()), 1)

    def test_failures_before_the_build_write_no_marker(self):
        self._load({'ANALYZER_TENSORRT': '1'}, tensorrt=None)
        self.assertEqual(self._failed_files(), [])

        class NoGpu:
            class cuda:
                @staticmethod
                def get_device_name(index):
                    raise RuntimeError('no gpu')
        modules = {'ultralytics': types.SimpleNamespace(YOLO=_FakeYolo), 'torch': NoGpu,
                   'tensorrt': types.SimpleNamespace(__version__='10.9.0')}
        with mock.patch.dict(sys.modules, modules), \
                mock.patch.dict(os.environ, {'ANALYZER_TENSORRT': '1'}), \
                mock.patch.object(detection, 'resolve_device', return_value='cuda'), \
                contextlib.redirect_stderr(io.StringIO()):
            detection.load_model(self.weights)
        self.assertEqual(self._failed_files(), [])

    def test_a_failing_engine_load_writes_no_marker(self):
        with open(self.engine, 'w') as handle:
            handle.write('corrupt')
        real_init = _FakeYolo.__init__

        def init(self, path, task=None):
            if path.endswith('.engine'):
                raise RuntimeError('bad engine')
            real_init(self, path, task)
        with mock.patch.object(_FakeYolo, '__init__', init):
            self._load({'ANALYZER_TENSORRT': '1'})
        self.assertEqual(self._failed_files(), [])

    def test_off_and_cpu_write_no_marker(self):
        with self._failing_export():
            self._load()
            self._load({'ANALYZER_TENSORRT': 'true'})
            self._load({'ANALYZER_TENSORRT': '1'}, device='cpu')
        self.assertEqual(self._failed_files(), [])

class PredictImgszTests(unittest.TestCase):
    def test_a_recorded_imgsz_is_passed(self):
        model = types.SimpleNamespace(_analyzer_imgsz=1280)
        self.assertEqual(detection.predict_imgsz(model), {'imgsz': 1280})

    def test_no_or_empty_imgsz_passes_nothing(self):
        self.assertEqual(detection.predict_imgsz(types.SimpleNamespace()), {})
        for empty in (None, 0):
            model = types.SimpleNamespace(_analyzer_imgsz=empty)
            self.assertEqual(detection.predict_imgsz(model), {})
