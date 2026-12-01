/*
 * AUTO-GENERATED FILE — DO NOT EDIT MANUALLY
 * MotionPet TinyML Static Header (`tinyml_model.h`)
 * Model: mlp_compact
 * Experimental Data Status: AWAITING_REAL_DATA
 * WARNING: MODELO DE ENGENHARIA (TREINADO EM DADOS SINTETICOS) — AINDA NAO VALIDADO EXPERIMENTALMENTE.
 * Hardware Status: NOT_VALIDATED_ON_ESP32_HARDWARE (Host C++ Parity Verified Only)
 *
 * Restricoes embarcadas atendidas:
 * - Zero alocacao dinamica (sem malloc/new/std::vector/std::string)
 * - Constantes imutaveis posicionadas em Flash/ROM (`static const`)
 * - Aritmetica `float` (IEEE-754 32-bit) nativa para a FPU do ESP-WROOM-32
 */

#ifndef MOTIONPET_TINYML_MODEL_H
#define MOTIONPET_TINYML_MODEL_H

#include <stdint.h>
#include <stdbool.h>

#ifndef TINYML_FREESTANDING
#include <math.h>
#define tinyml_fabsf(x) fabsf(x)
#define tinyml_sqrtf(x) sqrtf(x)
#define tinyml_expf(x)  expf(x)
#else
static inline float tinyml_fabsf(float x) {
    return (x < 0.0f) ? -x : x;
}

static inline float tinyml_sqrtf(float x) {
    if (x <= 0.0f) return 0.0f;
    double norm = (double)x;
    double scale = 1.0;
    while (norm >= 4.0) { norm *= 0.25; scale *= 2.0; }
    while (norm < 0.25) { norm *= 4.0; scale *= 0.5; }
    double g = 1.0;
    for (int i = 0; i < 7; ++i) {
        g = 0.5 * (g + norm / g);
    }
    return (float)(g * scale);
}

static inline float tinyml_expf(float x) {
    if (x <= -88.0f) return 0.0f;
    if (x >= 88.0f) return 1.65163625e38f;
    const double inv_ln2 = 1.44269504088896340736;
    const double ln2 = 0.69314718055994530942;
    double xd = (double)x;
    int k = (int)(xd * inv_ln2 + (xd >= 0.0 ? 0.5 : -0.5));
    double r = xd - (double)k * ln2;
    double term = 1.0;
    double sum = 1.0;
    for (int n = 1; n <= 10; ++n) {
        term *= r / (double)n;
        sum += term;
    }
    if (k >= 0) {
        while (k >= 30) { sum *= (double)(1U << 30); k -= 30; }
        sum *= (double)(1U << k);
    } else {
        int nk = -k;
        while (nk >= 30) { sum /= (double)(1U << 30); nk -= 30; }
        sum /= (double)(1U << nk);
    }
    return (float)sum;
}
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define TINYML_MODEL_NAME                     "mlp_compact"
#define TINYML_EXPERIMENTAL_STATUS            "AWAITING_REAL_DATA"
#define TINYML_IS_ENGINEERING_SYNTHETIC_MODEL 1

#define TINYML_NUM_FEATURES 11
#define TINYML_NUM_CLASSES  4
#define TINYML_WINDOW_SIZE  10

static const char* const TINYML_CLASS_NAMES[TINYML_NUM_CLASSES] = { "NEUTRAL", "APPROACH", "RETREAT", "HOLD" };

/* Parametros causais identicos ao treinamento Python (`PreprocessingConfig`) */
#define TINYML_MIN_VALID_CM          2.00000000e+00f
#define TINYML_MAX_VALID_CM          4.00000000e+02f
#define TINYML_SATURATION_CM         1.00000000e+02f
#define TINYML_MAX_HOLD_STEPS        2
#define TINYML_EMA_ALPHA             6.49999976e-01f
#define TINYML_INVERSION_DEADBAND_CM 8.00000012e-01f

typedef struct {
    float last_valid;
    bool has_last_valid;
    int16_t hold_count;
    float hist[3];
    int16_t hist_len;
    float ema;
    bool has_ema;
} TinyMlCausalFilter;

static inline void tinyml_filter_reset(TinyMlCausalFilter *f) {
    f->last_valid = 0.0f;
    f->has_last_valid = false;
    f->hold_count = 0;
    f->hist[0] = 0.0f;
    f->hist[1] = 0.0f;
    f->hist[2] = 0.0f;
    f->hist_len = 0;
    f->ema = 0.0f;
    f->has_ema = false;
}

static inline float tinyml_median_up_to_3(const float *v, int16_t n) {
    if (n <= 1) return v[0];
    if (n == 2) return 0.5f * (v[0] + v[1]);
    float a = v[0], b = v[1], c = v[2], t;
    if (a > b) { t = a; a = b; b = t; }
    if (b > c) { t = b; b = c; c = t; }
    if (a > b) { t = a; a = b; b = t; }
    return b;
}

static inline float tinyml_filter_step(
    TinyMlCausalFilter *f,
    float distance_cm,
    bool valid_ultrasonic,
    bool *out_was_invalid
) {
    bool ok = valid_ultrasonic && (distance_cm >= TINYML_MIN_VALID_CM) && (distance_cm <= TINYML_MAX_VALID_CM);
    float raw_val;
    if (ok) {
        raw_val = distance_cm;
        f->last_valid = raw_val;
        f->has_last_valid = true;
        f->hold_count = 0;
        if (out_was_invalid) *out_was_invalid = false;
    } else {
        if (out_was_invalid) *out_was_invalid = true;
        if (f->has_last_valid && f->hold_count < TINYML_MAX_HOLD_STEPS) {
            f->hold_count += 1;
            raw_val = f->last_valid;
        } else {
            raw_val = TINYML_SATURATION_CM;
        }
    }

    if (raw_val < TINYML_MIN_VALID_CM) raw_val = TINYML_MIN_VALID_CM;
    if (raw_val > TINYML_SATURATION_CM) raw_val = TINYML_SATURATION_CM;

    if (f->hist_len < 3) {
        f->hist[f->hist_len++] = raw_val;
    } else {
        f->hist[0] = f->hist[1];
        f->hist[1] = f->hist[2];
        f->hist[2] = raw_val;
    }

    float med = tinyml_median_up_to_3(f->hist, f->hist_len);
    if (!f->has_ema) {
        f->ema = med;
        f->has_ema = true;
    } else {
        f->ema = TINYML_EMA_ALPHA * med + (1.0f - TINYML_EMA_ALPHA) * f->ema;
    }
    return f->ema;
}

static inline void tinyml_extract_features(
    const float *distances_cm,
    const uint32_t *timestamps_ms,
    const uint8_t *ir_flags,
    const uint8_t *invalid_flags,
    uint16_t n,
    float out_features[TINYML_NUM_FEATURES]
) {
    if (n == 0) {
        for (uint16_t k = 0; k < TINYML_NUM_FEATURES; ++k) {
            out_features[k] = 0.0f;
        }
        return;
    }
    float d_min = distances_cm[0];
    float d_max = distances_cm[0];
    float d_sum = 0.0f;
    for (uint16_t i = 0; i < n; ++i) {
        float d = distances_cm[i];
        if (d < d_min) d_min = d;
        if (d > d_max) d_max = d;
        d_sum += d;
    }
    float d_mean = d_sum / (float)n;

    float var_sum = 0.0f;
    for (uint16_t i = 0; i < n; ++i) {
        float diff = distances_cm[i] - d_mean;
        var_sum += diff * diff;
    }
    float d_std = tinyml_sqrtf(var_sum / (float)n);

    float d_delta = distances_cm[n - 1] - distances_cm[0];
    float total_dt_s = ((float)(timestamps_ms[n - 1] - timestamps_ms[0])) / 1000.0f;
    if (total_dt_s < 1e-3f) total_dt_s = 1e-3f;
    float v_mean = d_delta / total_dt_s;

    float v_peak = 0.0f;
    int16_t inversions = 0;
    int8_t prev_sign = 0;
    for (uint16_t i = 0; i + 1 < n; ++i) {
        float step_d = distances_cm[i + 1] - distances_cm[i];
        float step_dt_s = ((float)(timestamps_ms[i + 1] - timestamps_ms[i])) / 1000.0f;
        if (step_dt_s < 1e-3f) step_dt_s = 1e-3f;
        float v_inst = step_d / step_dt_s;
        if (tinyml_fabsf(v_inst) > tinyml_fabsf(v_peak)) {
            v_peak = v_inst;
        }
        if (tinyml_fabsf(step_d) >= TINYML_INVERSION_DEADBAND_CM) {
            int8_t sign = (step_d > 0.0f) ? 1 : -1;
            if (prev_sign != 0 && sign != prev_sign) {
                inversions += 1;
            }
            prev_sign = sign;
        }
    }

    uint32_t t0 = timestamps_ms[0];
    float t_sum = 0.0f;
    for (uint16_t i = 0; i < n; ++i) {
        t_sum += ((float)(timestamps_ms[i] - t0)) / 1000.0f;
    }
    float t_mean = t_sum / (float)n;
    float cov_td = 0.0f;
    float var_t = 0.0f;
    for (uint16_t i = 0; i < n; ++i) {
        float rt = ((float)(timestamps_ms[i] - t0)) / 1000.0f;
        float dt_c = rt - t_mean;
        cov_td += dt_c * (distances_cm[i] - d_mean);
        var_t += dt_c * dt_c;
    }
    float trend_slope = (var_t > 1e-9f) ? (cov_td / var_t) : 0.0f;

    uint16_t ir_cnt = 0;
    uint16_t inv_cnt = 0;
    for (uint16_t i = 0; i < n; ++i) {
        if (ir_flags[i]) ir_cnt += 1;
        if (invalid_flags[i]) inv_cnt += 1;
    }

    out_features[0]  = d_min;
    out_features[1]  = d_max;
    out_features[2]  = d_mean;
    out_features[3]  = d_std;
    out_features[4]  = d_delta;
    out_features[5]  = v_mean;
    out_features[6]  = v_peak;
    out_features[7]  = trend_slope;
    out_features[8]  = (float)inversions;
    out_features[9]  = ((float)ir_cnt) / (float)n;
    out_features[10] = ((float)inv_cnt) / (float)n;
}

#define TINYML_MLP_LAYERS 3
#define TINYML_MLP_MAX_WIDTH 32
static const float TINYML_SCALER_MEAN[TINYML_NUM_FEATURES] = { 3.56214638e+01f, 7.42674179e+01f, 5.56161537e+01f, 1.42662086e+01f, -3.47559154e-01f, -5.14315069e-01f, -3.40436220e-01f, -4.53668475e-01f, 3.82431239e-01f, 2.14729365e-02f, 4.78260852e-02f };
static const float TINYML_SCALER_SCALE[TINYML_NUM_FEATURES] = { 2.46144066e+01f, 2.11487160e+01f, 2.29358234e+01f, 1.08539000e+01f, 4.49383850e+01f, 7.13449783e+01f, 4.36601837e+02f, 7.47541351e+01f, 6.13492310e-01f, 6.75358847e-02f, 6.87844381e-02f };
static const float TINYML_W0[352] = { 3.71049494e-02f, 6.52446806e-01f, 3.17290187e-01f, 1.00910552e-01f, 8.78668427e-02f, -1.88508451e-01f, -2.20508814e-01f, 1.54482201e-01f, -6.51417160e-03f, 3.46801996e-01f, -6.35539770e-01f, 4.32316363e-01f, 2.29927719e-01f, -4.44861948e-01f, -3.63750607e-01f, -1.98903635e-01f, -5.47191441e-01f, -3.56399506e-01f, 3.42570841e-02f, -2.83283681e-01f, 2.91252941e-01f, -2.18526974e-01f, -5.72413921e-01f, 6.01672195e-03f, -3.41661155e-01f, 1.30321726e-01f, -2.18726266e-02f, 4.75104153e-02f, 1.40355825e-01f, -4.21036929e-01f, -6.05605654e-02f, -1.43187538e-01f, -1.02341875e-01f, 7.82608092e-01f, 2.93962270e-01f, 2.43156910e-01f, -1.71649039e-01f, -5.19665897e-01f, 2.01483935e-01f, -2.06912741e-01f, -1.04590729e-01f, 2.06645560e-02f, -6.67321742e-01f, -3.47162634e-01f, -2.57305498e-03f, -3.26996557e-02f, -7.98098370e-02f, 2.52208382e-01f, -6.81375921e-01f, -4.59281355e-01f, 4.77019876e-01f, 4.94154155e-01f, 9.05988395e-01f, 2.67784327e-01f, -1.86872140e-01f, 3.32691491e-01f, -3.19584548e-01f, -7.11990774e-01f, -4.43194062e-01f, -4.38902706e-01f, -4.73021626e-01f, -2.06151471e-01f, -9.76907611e-02f, 3.01696733e-02f, -1.22937232e-01f, 1.52048975e-01f, -1.00854605e-01f, 3.81545901e-01f, -5.07232010e-01f, 6.68500125e-01f, 5.05015552e-01f, -7.57071078e-01f, -5.28352380e-01f, 8.70232433e-02f, 2.95168608e-01f, 1.73713729e-01f, 4.32020307e-01f, -6.10081375e-01f, -3.45277607e-01f, -7.36710846e-01f, 8.17514837e-01f, 3.78553957e-01f, -6.34091735e-01f, -8.47971439e-01f, -5.75227678e-01f, 4.01352569e-02f, 4.13875729e-01f, 4.52014863e-01f, 7.03127742e-01f, 1.69998422e-01f, -7.22937107e-01f, -1.12597294e-01f, 4.07893717e-01f, 3.52840692e-01f, 2.91948795e-01f, -3.33120167e-01f, -3.67535502e-01f, -3.71706277e-01f, -5.08109868e-01f, -6.44091606e-01f, -7.28018284e-01f, -1.62279934e-01f, -3.97424966e-01f, 2.78252184e-01f, 1.72081262e-01f, -9.04838324e-01f, 2.63148814e-01f, 1.52279377e-01f, -4.02728945e-01f, 1.11453235e-01f, -1.06955729e-01f, -1.28305122e-01f, 4.49037403e-01f, 5.96115291e-01f, -7.56295919e-02f, 8.17511737e-01f, 2.53031015e-01f, -1.22737348e-01f, 7.85782933e-01f, -8.54195282e-02f, 1.89194113e-01f, 8.52237523e-01f, -2.73691207e-01f, -6.50302827e-01f, -2.06677303e-01f, -3.63369018e-01f, -1.66739468e-02f, 2.24601492e-01f, -7.83558488e-01f, -1.50718868e-01f, -1.17096618e-01f, -5.13069570e-01f, 1.59559101e-02f, 1.83858462e-02f, 4.81747717e-01f, -2.77531385e-01f, -1.63766444e-01f, 6.18171632e-01f, -1.22655304e-02f, 2.20789954e-01f, 2.74429858e-01f, 1.14820518e-01f, 2.42698044e-01f, 1.64761429e-03f, -2.38106966e-01f, -2.29616076e-01f, 2.75554985e-01f, 7.92507082e-02f, -4.31104988e-01f, -2.03726560e-01f, 2.46939570e-01f, -1.50800347e-01f, -3.02152634e-01f, -6.96108714e-02f, 3.38965774e-01f, -4.34254944e-01f, 8.83061215e-02f, -8.64196643e-02f, -4.92445141e-01f, 6.86160102e-02f, -5.33636332e-01f, -7.05575123e-02f, 3.86634581e-02f, -2.97081262e-01f, -2.70004058e-03f, 3.84267777e-01f, 2.63679158e-02f, -3.89881134e-01f, -5.30157745e-01f, 5.45547903e-01f, 2.39067510e-01f, -4.89245951e-01f, -4.91849929e-02f, 1.09414838e-01f, 3.72741342e-01f, -9.10810381e-02f, 5.66978529e-02f, 3.89501937e-02f, 5.16353369e-01f, -1.87942132e-01f, -2.24073291e-01f, -3.09471160e-01f, 2.53587723e-01f, 3.23660940e-01f, -2.21111774e-01f, 4.51886654e-02f, 2.12382957e-01f, -2.07046986e-01f, -2.17452310e-02f, -4.79685038e-01f, -6.10801220e-01f, 1.95393875e-01f, 9.34368372e-01f, 3.60076576e-02f, -1.17396176e-01f, 6.47215322e-02f, -1.26676977e-01f, 1.48121476e-01f, 1.59854636e-01f, 4.10172164e-01f, 6.63825154e-01f, -6.13917232e-01f, -1.02840137e+00f, 4.21500504e-01f, -1.93569750e-01f, -8.40062320e-01f, -8.02856982e-01f, 2.90564954e-01f, -3.80079538e-01f, -5.72616160e-01f, 1.22983262e-01f, -1.50733054e-01f, 2.81369627e-01f, -8.15629303e-01f, 4.78933036e-01f, -4.50760722e-01f, -6.42596884e-03f, 4.22051549e-01f, 1.81442142e-01f, 6.13498092e-01f, 3.21353018e-01f, 3.64614069e-01f, -2.85007089e-01f, -8.75394493e-02f, -4.70262051e-01f, -1.89336255e-01f, 3.08440328e-01f, -1.09844111e-01f, 6.19436741e-01f, 3.95354092e-01f, 3.96715999e-01f, -2.54134506e-01f, -1.00698635e-01f, 3.12605560e-01f, -4.05895263e-02f, 3.08134556e-01f, -1.22088030e-01f, -2.26323694e-01f, -7.39210024e-02f, -5.34548521e-01f, 6.04128122e-01f, 6.36374533e-01f, 2.93294877e-01f, -2.37380818e-01f, -5.12441695e-01f, 4.59053069e-01f, 1.33550107e-01f, 4.72170651e-01f, 5.20015240e-01f, 4.51126367e-01f, -2.86740214e-01f, -3.12518299e-01f, 4.11148131e-01f, -1.40218154e-01f, -3.32851171e-01f, -1.50430277e-01f, 1.91390067e-01f, 3.10989201e-01f, 2.89340764e-01f, -4.56604660e-01f, 3.18748593e-01f, 1.60553634e-01f, -3.85445446e-01f, -7.53491744e-02f, 3.44170004e-01f, -1.28420010e-01f, 1.43123835e-01f, 3.45043361e-01f, -7.89236054e-02f, 3.73335108e-02f, 6.79366887e-02f, 1.73590705e-01f, 8.47177431e-02f, 2.46824995e-01f, -4.30814266e-01f, -3.91848952e-01f, 5.44588208e-01f, 2.42487013e-01f, 6.19889438e-01f, 1.26479924e-01f, 4.24006611e-01f, -2.09162146e-01f, -2.13558480e-01f, -3.95656615e-01f, 6.45720512e-02f, -5.21411002e-01f, -3.42999876e-01f, 1.08377188e-02f, -7.24480823e-02f, -1.73581094e-02f, -3.68628561e-01f, -3.08889687e-01f, -1.25425592e-01f, -1.25924423e-01f, -1.56657517e-01f, -1.38321761e-02f, 1.56755894e-01f, -4.82359052e-01f, 2.04622671e-01f, -4.15348232e-01f, -5.13252854e-01f, -5.90259172e-02f, 8.85995850e-02f, 4.98904251e-02f, 1.60226092e-01f, 3.13233465e-01f, -3.91354226e-02f, -2.03936428e-01f, 1.75977051e-01f, 2.27854261e-03f, -6.32378832e-02f, -5.36477268e-01f, 8.47584903e-02f, 3.53503942e-01f, 3.80645335e-01f, 3.44766587e-01f, 3.51151675e-02f, -1.10306248e-01f, -3.10107827e-01f, -4.10731792e-01f, 3.21620964e-02f, 1.82487746e-03f, 1.08984753e-01f, -2.29251325e-01f, 1.11462146e-01f, 9.37008709e-02f, 2.73129761e-01f, 2.15181768e-01f, -1.12185568e-01f, -2.32012257e-01f, -1.40549198e-01f, 1.01274863e-01f, -4.23176497e-01f, -7.79439807e-02f, -2.76847273e-01f, -1.96590826e-01f, 1.01130798e-01f, -8.45241398e-02f, -5.12984619e-02f, 6.34753481e-02f, -4.22351211e-02f, -3.36426646e-02f, -4.07691866e-01f, 2.58658469e-01f, 2.80597736e-03f, 1.40599599e-02f, 1.58178166e-01f, -1.20109186e-01f, 4.81562577e-02f, 1.06025763e-01f, 1.48610488e-01f, 2.72824496e-01f };
static const float TINYML_B0[32] = { 3.02226156e-01f, 6.38021007e-02f, -2.40856260e-01f, 4.06267881e-01f, -4.77107048e-01f, 1.91167772e-01f, 6.01531625e-01f, 1.09449260e-01f, 3.47819835e-01f, 5.26309907e-01f, 1.64485261e-01f, 1.81563646e-01f, 5.76398551e-01f, -3.25650334e-01f, 5.42355359e-01f, 5.43436885e-01f, 2.30568632e-01f, 1.49709478e-01f, -1.41643375e-01f, -1.53735191e-01f, -4.43668012e-03f, 3.97468001e-01f, -6.23812564e-02f, 1.58679575e-01f, 6.42039537e-01f, -2.80409962e-01f, 2.71537662e-01f, -4.42325383e-01f, -1.60780147e-01f, 6.29003823e-01f, 3.22885036e-01f, 1.59025952e-01f };
static const float TINYML_W1[512] = { -1.37087792e-01f, 3.01722556e-01f, -6.28202102e-42f, -6.89524174e-01f, 7.90131614e-02f, 3.32675070e-01f, 8.61515403e-01f, -5.36277518e-02f, 1.52361572e-01f, 4.75950688e-01f, 1.66300446e-01f, 2.81977564e-01f, 8.64056945e-01f, 6.41220093e-01f, 1.30592123e-01f, 1.85949266e-01f, 1.33717403e-01f, 7.12712228e-01f, -0.00000000e+00f, 3.67761165e-01f, -7.91642964e-01f, 3.94943923e-01f, -1.65994629e-01f, -4.67733532e-01f, 2.22971082e-01f, -8.94828588e-02f, -5.61625371e-03f, 2.47308373e-01f, 5.15436754e-02f, 7.49076128e-01f, -2.01280713e-02f, 7.01249391e-02f, -4.63237971e-01f, -3.64608526e-01f, 0.00000000e+00f, 3.33462924e-01f, 1.05242774e-01f, 3.09948295e-01f, -2.09530950e-01f, -2.21383721e-02f, -2.95304477e-01f, 1.66567802e-01f, -2.31993034e-01f, 6.80935383e-01f, -6.86873421e-02f, -4.61465120e-01f, -1.34741917e-01f, 3.11924636e-01f, -3.55790079e-01f, -2.26031974e-01f, -1.05327687e-17f, -7.52878236e-03f, -3.28761369e-01f, 4.30207968e-01f, 4.92832720e-01f, -7.18983948e-01f, -2.10287571e-01f, 6.25470579e-01f, 1.05308900e-02f, 1.17582403e-01f, 4.26197827e-01f, 3.63945782e-01f, 2.44272664e-01f, 3.92994314e-01f, -1.88200369e-01f, -6.00707650e-01f, 4.42973222e-35f, 3.59267741e-01f, 2.71478444e-01f, 4.77871951e-03f, -1.93728939e-01f, 4.10537481e-01f, 2.51305193e-01f, -6.25135839e-01f, -4.93923932e-01f, -1.26295472e-02f, 1.77132457e-01f, -3.27072442e-01f, 6.22718394e-01f, -2.35741377e-01f, 3.55421752e-01f, 6.88090399e-02f, 1.94219967e-42f, 5.95519125e-01f, -3.16962838e-01f, 5.23816466e-01f, -4.54318017e-01f, 1.08129032e-01f, -5.56867301e-01f, 5.91244519e-01f, 7.03658536e-02f, 3.32545042e-01f, -3.58987570e-01f, 1.86779723e-02f, 1.72740251e-01f, 2.30811492e-01f, 2.83899784e-01f, 4.23529148e-01f, -0.00000000e+00f, 6.26854122e-01f, -3.18406940e-01f, 3.52060944e-01f, -5.62836230e-01f, -1.34180799e-01f, 3.06023508e-01f, 3.68240476e-01f, -1.59555897e-02f, -8.29620957e-02f, -5.21472812e-01f, -4.42207068e-01f, -1.19297877e-01f, -3.07563208e-02f, -2.76958436e-01f, -4.25645053e-01f, 1.15873646e-13f, -2.76355520e-02f, 3.07340175e-01f, -2.21560672e-01f, 3.93923670e-01f, 6.14567697e-01f, 5.69626391e-01f, -3.13787043e-01f, 5.40091395e-01f, 4.64427441e-01f, 8.88387382e-01f, 4.14402604e-01f, 1.82343334e-01f, -3.01573485e-01f, 3.56017470e-01f, 3.40253741e-01f, -8.89827762e-15f, -6.71345830e-01f, -1.91189900e-01f, 1.33256078e-01f, 7.03186870e-01f, -1.16561688e-01f, 1.79358497e-01f, 2.18721583e-01f, 6.01848543e-01f, 3.02223861e-01f, 7.49041915e-01f, 3.88151318e-01f, -2.27604900e-02f, -3.27934295e-01f, 2.97151744e-01f, 4.08727676e-01f, 4.40672049e-31f, 1.09093034e+00f, 6.65881813e-01f, 3.90987247e-02f, -2.72294015e-01f, 6.80917799e-01f, 3.96406800e-01f, -2.67913461e-01f, -4.86161828e-01f, -4.52800453e-01f, -1.47510856e-01f, -5.68251371e-01f, 2.92950779e-01f, 1.41955286e-01f, 5.37251234e-01f, 8.04407243e-03f, -6.98760520e-22f, 6.89148068e-01f, 2.21204430e-01f, 8.13644975e-02f, -4.31283772e-01f, 6.37919962e-01f, -2.27036282e-01f, 1.16301998e-01f, 3.03386390e-01f, -2.88909823e-01f, -6.94900572e-01f, -7.28906095e-01f, 2.79372901e-01f, 2.62946188e-01f, -6.45817280e-01f, -2.80344039e-01f, -1.09407651e-24f, -4.06188428e-01f, -1.40442327e-01f, 1.64009854e-01f, 1.89836696e-01f, -1.39082834e-01f, 1.92580760e-01f, 5.05640060e-02f, 1.47993222e-01f, 2.92240024e-01f, 1.10343158e-01f, -1.30185649e-01f, 1.95202976e-01f, 4.15205598e-01f, -2.11712420e-02f, 5.28975427e-01f, -0.00000000e+00f, 2.01136753e-01f, -2.28397280e-01f, 4.79664952e-01f, -2.55169302e-01f, -2.66399026e-01f, 1.40969744e-02f, -5.66915842e-03f, -2.93609262e-01f, -3.70335549e-01f, -5.73032439e-01f, -2.05395669e-01f, -2.12141350e-01f, 2.35885262e-01f, 4.87818681e-02f, -1.02353305e-01f, 7.91500241e-20f, 2.35253379e-01f, 3.86309326e-01f, -4.81233686e-01f, -3.70987982e-01f, 1.03608951e-01f, -9.89736319e-02f, -4.21799213e-01f, -2.11946264e-01f, -4.13917840e-01f, -2.53549248e-01f, -3.16282928e-01f, -2.86618378e-02f, -2.31402695e-01f, 5.15928328e-01f, 4.25444216e-01f, -2.01466482e-14f, 6.91499472e-01f, -2.36192741e-03f, -4.55738008e-01f, -7.94437304e-02f, 6.52898908e-01f, -6.82538599e-02f, -2.53665745e-01f, 2.63074458e-01f, 2.36053616e-02f, -4.70851809e-01f, -4.64648038e-01f, 1.20748349e-01f, -8.24529380e-02f, 2.33188480e-01f, 1.37534007e-01f, 0.00000000e+00f, -3.71738933e-02f, -4.22606826e-01f, -4.03886259e-01f, 4.18857813e-01f, 5.55554569e-01f, 2.87144750e-01f, -1.01456895e-01f, -2.68699471e-02f, -1.49447471e-01f, 4.22849894e-01f, 1.05026484e-01f, -1.26920611e-01f, -4.14621353e-01f, -1.02252878e-01f, -2.56630212e-01f, -8.47654670e-34f, 5.96031487e-01f, -4.01300341e-01f, 6.97225153e-01f, -3.28429669e-01f, -3.60478252e-01f, -4.51822728e-01f, 5.46061754e-01f, -4.62337345e-01f, 1.56735346e-01f, -4.68637705e-01f, 1.93570927e-02f, -4.30244565e-01f, 2.37813324e-01f, 2.77810842e-01f, -5.70498332e-02f, -0.00000000e+00f, 6.90256834e-01f, -1.83753371e-01f, 4.53403682e-01f, -3.17933559e-01f, -8.61357078e-02f, -5.73517919e-01f, 6.68348297e-02f, -3.47304910e-01f, -1.31909341e-01f, -7.18030393e-01f, -6.54555738e-01f, -9.39583182e-02f, 5.75112343e-01f, 1.49897793e-02f, 2.16125667e-01f, 0.00000000e+00f, 5.33487380e-01f, -7.94792116e-01f, -2.18967125e-01f, 4.36308205e-01f, 4.39077020e-01f, 4.75151062e-01f, -3.57438415e-01f, -1.09664731e-01f, 5.85258640e-02f, 3.23932528e-01f, -3.79893869e-01f, 2.24360168e-01f, -3.41580182e-01f, 2.53978312e-01f, -5.20584345e-01f, 0.00000000e+00f, -4.39719819e-02f, 3.88123870e-01f, -5.97463071e-01f, -7.97076076e-02f, 6.00974560e-01f, 2.58915603e-01f, -3.51428539e-01f, -4.60320115e-01f, 2.15233266e-01f, 3.81325990e-01f, -4.45273012e-01f, 3.36546749e-01f, -7.35307038e-01f, -2.02521801e-01f, 3.59702051e-01f, -0.00000000e+00f, 1.17371418e-01f, -7.91415349e-02f, -1.19101003e-01f, 4.08084810e-01f, 4.46281433e-01f, -1.02261662e+00f, -1.64227813e-01f, -2.30262980e-01f, 3.19256723e-01f, 5.38745165e-01f, 6.59689844e-01f, -3.35460976e-02f, -1.27304375e-01f, 6.14096999e-01f, -1.35992661e-01f, -3.15703208e-16f, 5.00257492e-01f, 1.01009466e-01f, 4.52950984e-01f, -4.70023572e-01f, 4.75536197e-01f, 8.33563626e-01f, 4.71857525e-02f, -5.25183678e-01f, 1.69401169e-01f, -8.20988265e-04f, -7.86336064e-02f, 3.72348964e-01f, 5.14406145e-01f, -3.13462943e-01f, 3.55613649e-01f, 0.00000000e+00f, -3.37202311e-01f, 1.99738964e-01f, 2.64782943e-02f, 4.68756020e-01f, -2.56417543e-01f, -2.99676180e-01f, 6.02401733e-01f, 2.49883041e-01f, -4.89419997e-02f, 5.74879944e-01f, -1.95465721e-02f, -3.91409457e-01f, 4.33885098e-01f, 7.68247962e-01f, 4.44039762e-01f, -1.46386650e-24f, 9.35598612e-01f, -3.83388489e-01f, 9.38552022e-02f, -9.85509381e-02f, 1.97984636e-01f, -3.95301908e-01f, -4.58367988e-02f, -3.31123233e-01f, -3.62973094e-01f, -9.61176515e-01f, -1.34841097e-03f, 1.01593941e-01f, 3.36983353e-01f, 1.96588024e-01f, 3.59299302e-01f, -4.71204123e-21f, 5.57415843e-01f, -5.52924812e-01f, 2.87294924e-01f, 4.25781794e-02f, -7.11338580e-01f, -9.31546628e-01f, 6.96187973e-01f, 2.68467367e-01f, -6.99005798e-02f, -1.15876511e-01f, 2.12829530e-01f, -7.00252771e-01f, 2.78040975e-01f, -8.12820017e-01f, -2.42387787e-01f, 0.00000000e+00f, -1.72061175e-01f, 1.20706810e-02f, 6.29604936e-01f, 9.96198282e-02f, -2.75463820e-01f, 2.75521994e-01f, 5.74441195e-01f, -4.90456969e-01f, 9.51159775e-01f, 6.58683836e-01f, -2.53173739e-01f, 2.79117137e-01f, 6.58319294e-01f, 9.83913839e-02f, -1.26731634e-01f, -0.00000000e+00f, 2.54386842e-01f, -1.19514428e-01f, -9.50173195e-03f, 4.65985626e-01f, 5.11276901e-01f, 3.64051551e-01f, -3.44615221e-01f, 4.83459681e-01f, 3.10880870e-01f, 6.60575703e-02f, 2.71056920e-01f, 4.75320160e-01f, -1.12559915e-01f, -5.47909141e-01f, -2.46005073e-01f, -2.16398199e-15f, -5.58745503e-01f, 5.30195534e-01f, -2.18863964e-01f, 4.19272631e-01f, -1.42745540e-01f, -7.51577392e-02f, 5.77787936e-01f, 1.86549261e-01f, 9.74348634e-02f, 8.37626576e-01f, 4.56679285e-01f, -9.75570381e-02f, 1.24240153e-01f, -2.21554324e-01f, -4.22447711e-01f, -0.00000000e+00f, 4.07014519e-01f, 4.95992780e-01f, 1.25657499e-01f, -2.16241509e-01f, -2.11082593e-01f, -2.54618675e-01f, 3.95934075e-01f, -5.02719760e-01f, 6.44962966e-01f, -4.98411000e-01f, -5.15621841e-01f, -3.53399515e-01f, 5.80481946e-01f, -2.77749717e-01f, 1.52035445e-01f, -2.85286467e-16f, 1.24559857e-01f, -1.85811818e-01f, 7.41279602e-01f, 4.33644429e-02f, -3.98881197e-01f, -7.88774610e-01f, 5.66664219e-01f, 3.30852240e-01f, -3.92991126e-01f, 4.37728822e-01f, 2.08860800e-01f, -2.19575793e-01f, 4.45200443e-01f, 3.42782699e-02f, -2.03589257e-03f, 1.64543335e-26f, -9.56386998e-02f, 4.17743415e-01f, 4.45830047e-01f, -6.43079728e-02f, 5.38624711e-02f, 3.30353677e-02f, 1.67885140e-01f, -2.95178473e-01f, -6.16852105e-01f, 2.47312456e-01f, 1.23649068e-01f, -6.13086104e-01f, 3.39702256e-02f, -1.60136074e-01f, 7.58616477e-02f, -2.32498021e-13f, 1.46370962e-01f, 2.99852282e-01f, -3.17181170e-01f, 5.71714751e-02f, 3.42985056e-02f, -1.29172295e-01f, -2.43693814e-01f, 1.29697844e-01f, 2.03606769e-01f, 2.96876699e-01f, -2.51015514e-01f, 1.76366732e-01f, -2.54387051e-01f };
static const float TINYML_B1[16] = { 9.62474942e-02f, 5.83862722e-01f, -3.44359636e-01f, -9.43545923e-02f, -4.26453114e-01f, -2.30844826e-01f, -2.00555474e-01f, 8.90124664e-02f, -4.71852114e-03f, 4.44370687e-01f, 4.57974941e-01f, -3.20024788e-01f, -1.06076904e-01f, 5.38276625e-04f, -1.99018773e-02f, -6.53356314e-02f };
static const float TINYML_W2[64] = { -7.30085000e-02f, -5.66087663e-01f, 6.27242446e-01f, -3.51943344e-01f, -1.29645780e-01f, 5.19679010e-01f, 6.63258135e-01f, -8.34311664e-01f, 6.04349903e-10f, 0.00000000e+00f, 6.60787780e-09f, 3.35703653e-14f, 3.50673676e-01f, -1.34501565e+00f, 4.62998331e-01f, -4.28577513e-01f, 1.04185855e-02f, -8.97622585e-01f, -1.06748462e+00f, 1.11365783e+00f, 8.63477111e-01f, -1.42862555e-02f, -8.46780598e-01f, -5.74994087e-01f, -9.62832808e-01f, 9.27810848e-01f, -8.90749753e-01f, 2.24198788e-01f, -7.67436445e-01f, -3.50255132e-01f, 5.95402777e-01f, 5.80546975e-01f, -7.99073875e-01f, -1.29657888e+00f, -6.72596470e-02f, 9.19539750e-01f, 8.24727297e-01f, 5.14423549e-01f, -5.22489429e-01f, -2.24129707e-01f, -6.90271020e-01f, 7.47110069e-01f, -5.05369231e-02f, -2.66031742e-01f, 1.75706521e-01f, -5.60584486e-01f, -1.04500556e+00f, 3.99987698e-01f, -9.03353691e-01f, 6.74374223e-01f, -1.08952749e+00f, 3.67793351e-01f, -5.61616123e-01f, 9.72796321e-01f, 5.04882634e-02f, -1.30671597e+00f, -1.51041657e-01f, -4.47199076e-01f, 2.98487782e-01f, 7.96518564e-01f, 6.25168800e-01f, -5.67915797e-01f, -1.04674268e+00f, -5.21478355e-01f };
static const float TINYML_B2[4] = { 1.61744207e-01f, -4.67536688e-01f, 1.74486697e-01f, -8.19397420e-02f };

static inline int tinyml_infer_proba(
    const float features[TINYML_NUM_FEATURES],
    float out_probs[TINYML_NUM_CLASSES]
) {
    float cur[TINYML_MLP_MAX_WIDTH];
    float nxt[TINYML_MLP_MAX_WIDTH];

    for (int i = 0; i < TINYML_NUM_FEATURES; ++i) {
        cur[i] = (features[i] - TINYML_SCALER_MEAN[i]) / TINYML_SCALER_SCALE[i];
    }

    for (int o = 0; o < 32; ++o) {
        float acc = TINYML_B0[o];
        for (int i = 0; i < 11; ++i) {
            acc += cur[i] * TINYML_W0[i * 32 + o];
        }
        if (acc < 0.0f) acc = 0.0f;
        nxt[o] = acc;
    }
    for (int o = 0; o < 32; ++o) { cur[o] = nxt[o]; }

    for (int o = 0; o < 16; ++o) {
        float acc = TINYML_B1[o];
        for (int i = 0; i < 32; ++i) {
            acc += cur[i] * TINYML_W1[i * 16 + o];
        }
        if (acc < 0.0f) acc = 0.0f;
        nxt[o] = acc;
    }
    for (int o = 0; o < 16; ++o) { cur[o] = nxt[o]; }

    for (int o = 0; o < 4; ++o) {
        float acc = TINYML_B2[o];
        for (int i = 0; i < 16; ++i) {
            acc += cur[i] * TINYML_W2[i * 4 + o];
        }
        
        nxt[o] = acc;
    }
    for (int o = 0; o < 4; ++o) { cur[o] = nxt[o]; }

    float max_logit = cur[0];
    for (int c = 1; c < TINYML_NUM_CLASSES; ++c) {
        if (cur[c] > max_logit) max_logit = cur[c];
    }
    float sum_exp = 0.0f;
    for (int c = 0; c < TINYML_NUM_CLASSES; ++c) {
        out_probs[c] = tinyml_expf(cur[c] - max_logit);
        sum_exp += out_probs[c];
    }
    int best_cls = 0;
    for (int c = 0; c < TINYML_NUM_CLASSES; ++c) {
        out_probs[c] /= sum_exp;
        if (out_probs[c] > out_probs[best_cls]) {
            best_cls = c;
        }
    }
    return best_cls;
}

static inline int tinyml_infer(
    const float features[TINYML_NUM_FEATURES],
    float *out_confidence
) {
    float probs[TINYML_NUM_CLASSES];
    int best = tinyml_infer_proba(features, probs);
    if (out_confidence) {
        *out_confidence = probs[best];
    }
    return best;
}

#ifdef __cplusplus
}
#endif

#endif // MOTIONPET_TINYML_MODEL_H
