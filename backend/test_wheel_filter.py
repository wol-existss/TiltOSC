import math
import unittest

from wheel_filter import WheelAngleKalmanFilter


class WheelAngleKalmanFilterTests(unittest.TestCase):
    def test_corrects_across_angle_wrap_boundary(self):
        wheel_filter = WheelAngleKalmanFilter()
        initial_angle = wheel_filter.update(0.0, 0.0, 0.99)

        result = wheel_filter.update(0.0, 1.0 / 60.0, -0.99)
        wrapped_difference = ((result - initial_angle + 1.0) % 2.0) - 1.0

        self.assertLess(abs(wrapped_difference), 0.05)
        self.assertGreater(result, 1.0)

    def test_gyro_predicts_angle_without_gravity_measurement(self):
        wheel_filter = WheelAngleKalmanFilter()
        wheel_filter.update(0.0, 0.0, 0.0)

        result = wheel_filter.update(1.0, 0.1, None)

        self.assertAlmostEqual(result, 0.1 / math.pi)

    def test_initializes_from_gravity_measurement(self):
        wheel_filter = WheelAngleKalmanFilter()

        self.assertAlmostEqual(wheel_filter.update(0.0, 0.0, 0.25), 0.25)

    def test_rejects_flat_gravity_projection(self):
        self.assertIsNone(WheelAngleKalmanFilter.gravity_angle(0.01, -0.01, 9.8))

    def test_accepts_shallow_but_measurable_gravity_projection(self):
        angle = WheelAngleKalmanFilter.gravity_angle(0.6, 0.0, 9.8)

        self.assertIsNotNone(angle)

    def test_calibration_uses_current_measurement_not_lagging_filter_state(self):
        wheel_filter = WheelAngleKalmanFilter()
        wheel_filter.update(0.0, 0.0, 0.1)
        gravity_angle = 0.15

        calibration_angle = wheel_filter.angle_for_gravity(gravity_angle)
        wheel_filter.align_to_gravity(gravity_angle, calibration_angle)
        result = wheel_filter.update(0.0, 0.0, gravity_angle)

        self.assertAlmostEqual(result, gravity_angle)

    def test_current_measurement_uses_continuous_angle_branch(self):
        wheel_filter = WheelAngleKalmanFilter()
        wheel_filter.update(0.0, 0.0, 0.99)
        wheel_filter.update(math.pi, 0.1, None)

        self.assertAlmostEqual(wheel_filter.angle_for_gravity(-0.91), 1.09)


if __name__ == "__main__":
    unittest.main()
