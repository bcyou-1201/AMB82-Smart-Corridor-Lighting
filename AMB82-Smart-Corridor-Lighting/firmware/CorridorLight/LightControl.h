#pragma once
#include <stdint.h>
#include <math.h>
#include <stdlib.h>

inline int levelForLux(float lux) {
    if (!isfinite(lux) || lux < 0) return 0;
    if (lux >= 50) return 0;
    if (lux >= 40) return 1;
    if (lux >= 30) return 2;
    if (lux >= 20) return 3;
    if (lux >= 10) return 4;
    return 5;
}

class LightControl {
public:
    int count = 0;
    bool aiUsed = false;
    uint32_t lastMotion = 0;
    static constexpr uint32_t LEVEL_HOLD_MS = 5000;
    uint32_t changedAt = 0;
    bool holding = false;
    bool motionSeen = false;

    void step(uint32_t now, bool motion, bool ready, bool valid,
              float ambient, int aiCount, bool aiFresh, uint32_t hold) {
        if (!ready || !valid) {
            holding = false;
            count = 0;
            aiUsed = false;
            return;
        }
        if (motion) {
            lastMotion = now;
            motionSeen = true;
        }
        if (!motionSeen || uint32_t(now - lastMotion) >= hold) {
            holding = false;
            count = 0;
            aiUsed = false;
            return;
        }
        // A change to zero due to daylight also starts a hold.
        // Motion timeout and invalid input above always override it.
        if (holding && uint32_t(now - changedAt) < LEVEL_HOLD_MS) return;
        holding = false;
        const int baseline = levelForLux(ambient);
        aiUsed = baseline > 0 && aiFresh && aiCount >= 1 && aiCount <= 5 &&
                 abs(aiCount - baseline) <= 1;
        const int target = aiUsed ? aiCount : baseline;
        if (target != count) {
            count = target;
            changedAt = now;
            holding = true;
        }
    }
};
