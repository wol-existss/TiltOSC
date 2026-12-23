import math


class WheelAngleKalmanFilter:
    angle_period = 2.0
    minimum_gravity_projection_ratio = 0.05
    process_noise = 0.15
    measurement_noise = 0.01

    def __init__(self):
        self.angle = None
        self.variance = 0.0
        self.gravity_offset = 0.0

    @classmethod
    def _wrap_angle(cls, angle):
        return ((angle + 1.0) % cls.angle_period) - 1.0

    @classmethod
    def gravity_angle(cls, gx, gy, gz):
        projection = math.hypot(gx, gy)
        gravity_magnitude = math.sqrt(gx * gx + gy * gy + gz * gz)
        if gravity_magnitude == 0.0 or projection < (
            cls.minimum_gravity_projection_ratio * gravity_magnitude
        ):
            return None
        return math.atan2(gy, gx) / math.pi + 0.5

    def align_to_gravity(self, gravity_angle, angle):
        self.angle = angle
        self.gravity_offset = angle - gravity_angle
        self.variance = self.measurement_noise

    def angle_for_gravity(self, gravity_angle):
        measured_angle = gravity_angle + self.gravity_offset
        if self.angle is None:
            return self._wrap_angle(measured_angle)
        return self.angle + self._wrap_angle(measured_angle - self.angle)

    def update(self, gyro_rate, delta_seconds, gravity_angle):
        if self.angle is None:
            if gravity_angle is None:
                return None
            self.angle = self._wrap_angle(gravity_angle + self.gravity_offset)
            self.variance = self.measurement_noise
            return self.angle

        predicted_angle = self.angle + gyro_rate * delta_seconds / math.pi
        predicted_variance = self.variance + self.process_noise * delta_seconds

        if gravity_angle is None:
            self.angle = predicted_angle
            self.variance = predicted_variance
            return self.angle

        innovation = self._wrap_angle(
            gravity_angle + self.gravity_offset - predicted_angle
        )
        kalman_gain = predicted_variance / (
            predicted_variance + self.measurement_noise
        )
        self.angle = predicted_angle + kalman_gain * innovation
        self.variance = (1.0 - kalman_gain) * predicted_variance
        return self.angle
