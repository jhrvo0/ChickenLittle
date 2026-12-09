/*
 * AUTO-GENERATED FILE — DO NOT EDIT MANUALLY
 * MotionPet TinyML Static Header (`tinyml_model.h`)
 * Model: mlp_compact
 * Experimental Data Status: EVALUATED_ON_REAL_DATA
 * MODELO TREINADO E AVALIADO EM DADOS FISICOS REAIS.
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
#define TINYML_EXPERIMENTAL_STATUS            "EVALUATED_ON_REAL_DATA"
#define TINYML_IS_ENGINEERING_SYNTHETIC_MODEL 0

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
static const float TINYML_SCALER_MEAN[TINYML_NUM_FEATURES] = { 6.13988571e+01f, 6.33137131e+01f, 6.22670937e+01f, 6.51458859e-01f, -2.66202055e-02f, -4.22170125e-02f, 2.37881660e-01f, -1.50429169e-02f, 8.22989270e-02f, 0.00000000e+00f, 6.29144721e-04f };
static const float TINYML_SCALER_SCALE[TINYML_NUM_FEATURES] = { 2.90556602e+01f, 2.84959736e+01f, 2.86574459e+01f, 2.52532268e+00f, 5.65653467e+00f, 8.97839642e+00f, 6.36916389e+01f, 9.71496677e+00f, 3.04187000e-01f, 1.00000000e+00f, 1.74348559e-02f };
static const float TINYML_W0[352] = { 2.20988065e-01f, 5.72747231e-01f, 2.92184949e-01f, 1.62777737e-01f, -2.94518292e-01f, -1.83072075e-01f, -1.34080842e-01f, 3.76326233e-01f, 8.73381570e-02f, 1.03245690e-01f, -2.85216659e-01f, 5.44626832e-01f, 5.92171609e-01f, -2.72945732e-01f, -3.14237356e-01f, -1.47943318e-01f, -4.02258247e-01f, -8.96884594e-03f, -6.13817386e-02f, -3.38639170e-01f, 2.96430779e-03f, -8.81467387e-02f, -3.76267880e-01f, 1.21588007e-01f, 7.27832168e-02f, 1.32206958e-02f, -2.77790934e-01f, -3.13402736e-04f, 6.39246851e-02f, -7.05547333e-02f, -1.67773254e-02f, -4.43002492e-01f, -1.35726735e-01f, 6.94565535e-01f, 3.45547676e-01f, 2.29244441e-01f, -2.52249658e-01f, -3.43768984e-01f, 2.88084745e-01f, 5.93380034e-02f, -1.63770303e-01f, 2.41971165e-01f, -4.35761511e-01f, 6.02698028e-01f, 3.57679039e-01f, 3.57131548e-02f, -3.24798018e-01f, -1.18018491e-02f, -1.79278284e-01f, -2.84345746e-01f, 5.01552820e-01f, 4.99800183e-02f, 3.51043046e-01f, 4.17535216e-01f, -7.61117339e-02f, 4.36422169e-01f, -1.17538586e-01f, -3.63360822e-01f, -4.92763966e-01f, -6.80097612e-03f, -2.17383797e-03f, 9.49570462e-02f, 1.31494299e-01f, -2.36243322e-01f, 1.67730927e-01f, 3.64517510e-01f, -1.54272407e-01f, 2.48508871e-01f, -3.82460892e-01f, 3.75339955e-01f, 3.87804359e-01f, -9.77000445e-02f, -3.05124611e-01f, 1.47523820e-01f, 1.38861194e-01f, 4.34642464e-01f, 5.54810107e-01f, -4.22811002e-01f, -2.68354326e-01f, -1.99248344e-01f, -3.80059779e-02f, 1.33172333e-01f, 8.47911555e-03f, -5.88452041e-01f, -1.14186086e-01f, 3.70407365e-02f, -6.04639910e-02f, 3.81355643e-01f, 4.51784104e-01f, -2.11882174e-01f, -4.12610203e-01f, 7.01258564e-03f, 1.15345784e-01f, 3.63299251e-01f, 1.78648919e-01f, -2.64703125e-01f, -3.76511782e-01f, -1.44084990e-01f, -4.74478513e-01f, -3.40374291e-01f, -6.11816645e-01f, -3.89093421e-02f, -3.87313753e-01f, 1.06711291e-01f, 3.79999965e-01f, -9.76170227e-02f, -6.27503097e-01f, 9.71100256e-02f, -3.48043501e-01f, -2.54030019e-01f, -4.60774034e-01f, -8.04229558e-01f, 4.88685489e-01f, 3.75429004e-01f, 4.08857793e-01f, 3.85644376e-01f, 3.58159900e-01f, -8.25710416e-01f, 4.46812570e-01f, -1.11932129e-01f, 2.75106519e-01f, 4.87956673e-01f, -6.81065261e-01f, -1.79810513e-08f, -7.71568716e-02f, -1.60464749e-01f, 3.24530333e-01f, 4.49085802e-01f, -3.95307332e-01f, 1.63664922e-01f, 6.81214333e-02f, -2.46212669e-02f, -7.02784881e-02f, 5.31703187e-03f, 1.70078546e-01f, -2.18349919e-01f, -1.43804297e-01f, 2.16812044e-01f, -4.30926770e-01f, 2.74585575e-01f, 4.01453316e-01f, -3.92174244e-01f, -1.37712434e-01f, -1.88715965e-01f, 2.52494037e-01f, -5.81205666e-01f, 2.89808661e-01f, -1.53062284e-01f, -4.59891945e-01f, -3.92007269e-02f, 6.00733995e-01f, -1.68869004e-01f, -1.66511104e-01f, 1.65950954e-01f, 4.14428115e-01f, 0.00000000e+00f, 1.36082890e-02f, 2.38488354e-02f, -1.48743913e-01f, 5.57258539e-02f, -1.37525335e-01f, 2.48386368e-01f, 2.23388880e-01f, -2.37242710e-02f, -9.13895443e-02f, 3.50840747e-01f, -2.61265248e-01f, -3.17354202e-01f, -4.79120284e-01f, 1.41555667e-01f, -2.19485313e-01f, -3.59536648e-01f, 8.02992210e-02f, -4.09850627e-01f, -3.57479677e-02f, -2.74248391e-01f, 5.31142831e-01f, -3.34811717e-01f, 5.12191772e-01f, -4.15623307e-01f, -2.56640494e-01f, -1.52363271e-01f, 6.11672223e-01f, 2.46924266e-01f, -8.44455287e-02f, 2.74398893e-01f, 2.96150535e-01f, -0.00000000e+00f, -9.30754654e-03f, -3.50661397e-01f, -2.50911713e-01f, 1.77730128e-01f, 4.44719166e-01f, 1.63537845e-01f, -4.80577350e-02f, -4.12801318e-02f, 4.37619239e-01f, 6.24935746e-01f, 7.31213987e-02f, 4.35277492e-01f, 1.35174736e-01f, -7.51851320e-01f, 1.43566519e-01f, 2.71248311e-01f, 1.78282768e-01f, -6.45056725e-01f, -3.36622208e-01f, 7.15464711e-01f, -5.15682936e-01f, -4.05129552e-01f, 1.39996588e-01f, 1.43350095e-01f, 7.56791055e-01f, -3.01939905e-01f, -3.54701847e-01f, -2.66859949e-01f, -4.09244597e-02f, -7.12821409e-02f, -1.82205349e-01f, 1.42792314e-42f, 1.04089230e-02f, 4.62814242e-01f, -6.98854983e-01f, -8.53615403e-02f, -9.74534154e-02f, -6.93306625e-02f, 4.59368706e-01f, -2.36941744e-02f, 5.39838850e-01f, 1.58713311e-01f, 4.09091741e-01f, -2.91136298e-02f, 5.86727299e-02f, 2.61403352e-01f, -4.82359499e-01f, -1.12470128e-01f, -1.81100875e-01f, -2.51504272e-01f, 1.78636640e-01f, 7.48143345e-02f, 2.92724282e-01f, 2.12765858e-01f, 6.16858721e-01f, -1.72863916e-01f, -6.07197225e-01f, 3.56721640e-01f, -1.30769938e-01f, 1.96344867e-01f, 3.28897685e-01f, 2.33841151e-01f, -5.83868474e-02f, 0.00000000e+00f, 4.45140414e-02f, -1.94169432e-01f, -3.54470193e-01f, 9.32804123e-02f, 1.53296694e-01f, 3.67886662e-01f, 3.97409141e-01f, -4.81102198e-01f, 1.16820134e-01f, 4.39939469e-01f, -6.98557675e-01f, -7.15600014e-01f, 4.30198312e-01f, 2.11981349e-02f, 1.91582873e-01f, -3.12665880e-01f, 1.14031456e-01f, -3.06652576e-01f, 4.30298716e-01f, 1.50417849e-01f, 3.80112566e-02f, 3.18105966e-01f, 3.59387338e-01f, 4.06771392e-01f, 2.78316081e-01f, 9.41308588e-02f, 9.70221460e-02f, -7.17411339e-02f, 2.90187746e-01f, -3.09738547e-01f, -2.18933195e-01f, -7.16224520e-07f, -1.32857182e-04f, -9.75512266e-01f, -6.59937024e-01f, 1.57969445e-01f, 0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, 0.00000000e+00f, -2.34696105e-01f, -2.47379746e-02f, 8.90477151e-02f, -8.22463259e-02f, 8.83242711e-02f, -3.61686610e-02f, -1.48985028e-01f, 3.90938163e-01f, 1.32111505e-01f, -1.79765046e-01f, -1.55843571e-01f, 2.25332245e-01f, -1.53456822e-01f, 1.73209846e-01f, -2.15523556e-01f, -2.13462874e-01f, 8.46947953e-02f, 1.11183934e-01f, 1.27016246e-01f, -5.41218184e-02f, -1.01499282e-01f, -2.91575760e-01f, -2.84248263e-01f, -6.60705641e-02f, -3.85435522e-01f, -2.74374746e-02f, -1.53867215e-01f, -0.00000000e+00f, -4.18527452e-05f, 7.39652663e-02f, -1.62027404e-01f, 2.88841158e-01f };
static const float TINYML_B0[32] = { 8.67637336e-01f, -2.04786137e-01f, -3.23307723e-01f, 5.44645607e-01f, -7.79158592e-01f, 4.78235722e-01f, 8.53513777e-01f, 7.74170816e-01f, -1.12900354e-01f, 7.79619932e-01f, -1.76563248e-01f, 4.45354551e-01f, 7.80169129e-01f, -3.85246724e-01f, 2.49597073e-01f, 7.64327765e-01f, -7.81658947e-01f, -6.85058460e-02f, -8.70868340e-02f, -1.00866258e+00f, 5.25134802e-02f, 6.56150162e-01f, -4.94931936e-01f, 5.01770616e-01f, 9.80836809e-01f, -7.97677636e-01f, 4.63051826e-01f, -1.87844172e-01f, -2.04993218e-01f, 7.71677971e-01f, 4.15430516e-01f, -9.09279287e-02f };
static const float TINYML_W1[512] = { 5.87351441e-01f, 3.88078660e-01f, -0.00000000e+00f, 1.83862835e-01f, -2.35065296e-01f, 1.87022954e-01f, 6.54927254e-01f, -1.14879366e-02f, -1.40177488e-01f, 4.70941842e-01f, 2.74879932e-01f, 3.97465020e-01f, 5.56463122e-01f, -5.13868630e-01f, 3.64070237e-01f, 7.63024509e-01f, 3.18394721e-01f, 7.80918419e-01f, -0.00000000e+00f, 1.12212382e-01f, 1.75050721e-01f, 3.97057801e-01f, -3.96641523e-01f, -4.92884129e-01f, -3.00753135e-02f, 6.01549670e-02f, -2.25007027e-01f, -2.50712305e-01f, 4.78560060e-01f, -1.32815540e-01f, -3.79702598e-01f, -8.22795928e-03f, 2.15596184e-01f, -3.20198238e-01f, 0.00000000e+00f, 5.85603118e-02f, 4.42379713e-02f, 4.41766560e-01f, -2.86044627e-01f, 5.08888736e-02f, -4.80608165e-01f, 2.98223019e-01f, -3.50643903e-01f, 2.56537825e-01f, 1.50870040e-01f, -7.20270872e-01f, -1.02328375e-01f, 7.33831376e-02f, 6.07466817e-01f, -2.44018972e-01f, 0.00000000e+00f, 2.41165414e-01f, -7.88720266e-04f, 3.37134421e-01f, -3.04975837e-01f, -1.71742011e-02f, 8.60839263e-02f, 3.58889371e-01f, -3.50964695e-01f, 9.20842811e-02f, -2.45103464e-01f, 1.03065167e-02f, 2.46534012e-02f, 3.06036055e-01f, -6.66545272e-01f, -5.80661118e-01f, 0.00000000e+00f, 2.77664624e-02f, -2.02100396e-01f, 3.44036035e-02f, -4.81501162e-01f, 4.90796566e-01f, -9.08341035e-02f, -2.26704463e-01f, -6.69952869e-01f, 3.89407985e-02f, -1.34671807e-01f, 2.39604264e-01f, 6.77990675e-01f, -6.17775857e-01f, 2.09480986e-01f, -2.55436480e-01f, 0.00000000e+00f, 5.06568789e-01f, 1.08690977e-01f, 5.44283867e-01f, -2.85538256e-01f, 4.93900239e-01f, -1.27309695e-01f, 6.34982467e-01f, 1.79476172e-01f, 4.27282482e-01f, -2.53590047e-02f, -5.36221974e-02f, 4.66876507e-01f, 2.39874363e-01f, 6.59322619e-01f, -1.95889194e-02f, 0.00000000e+00f, 9.11834359e-01f, -1.33931458e-01f, 6.23946428e-01f, 5.77859163e-01f, -4.97761607e-01f, 5.81407249e-01f, 7.10823715e-01f, 5.20641208e-01f, 8.11521858e-02f, 2.03766212e-01f, -1.03843498e+00f, -5.87314904e-01f, 4.77967203e-01f, 4.04370695e-01f, -4.59265143e-01f, -0.00000000e+00f, 9.23097193e-01f, -1.07235990e-01f, 4.50214356e-01f, 6.24047399e-01f, 9.59809944e-02f, 3.34842533e-01f, 5.45957804e-01f, 1.00830030e+00f, 3.56470644e-01f, 9.99490499e-01f, -8.07558179e-01f, 5.44379093e-02f, 7.00870335e-01f, 9.88247022e-02f, 3.68724644e-01f, -0.00000000e+00f, -5.54372847e-01f, 1.44418418e-01f, -3.82346548e-02f, 2.60402977e-01f, -4.64595156e-03f, -1.47783374e-02f, -3.34511191e-01f, 3.51419181e-01f, 2.43038133e-01f, 2.33779460e-01f, 1.42497882e-01f, 1.33204788e-01f, -3.29252332e-01f, 6.33922160e-01f, 1.35744011e+00f, -0.00000000e+00f, 2.20837817e-02f, -4.38898653e-01f, 1.13424525e-01f, 2.90166110e-01f, 1.56522647e-01f, 2.10929140e-01f, -4.57429975e-01f, -5.98111562e-02f, -6.08111501e-01f, 3.73893023e-01f, 6.92025006e-01f, -7.19678625e-02f, 6.44328818e-02f, -2.22714290e-01f, 1.24063194e-01f, -0.00000000e+00f, -8.65405425e-02f, 9.21898037e-02f, -5.41258678e-02f, -6.41553849e-02f, 5.18415749e-01f, -2.45214373e-01f, -6.87055171e-01f, 2.19551921e-01f, -3.64083163e-02f, -4.50035959e-01f, 1.30388975e-01f, 5.60604215e-01f, -1.06674366e-01f, 5.68537951e-01f, -5.07786095e-01f, -0.00000000e+00f, 6.92314133e-02f, 6.98459089e-01f, -2.96461523e-01f, -2.92944670e-01f, 2.30599895e-01f, 5.01645327e-01f, -1.86796233e-01f, -8.66353065e-02f, 2.34237120e-01f, 1.51065171e-01f, 3.90444636e-01f, 3.01306486e-01f, 2.60175735e-01f, 9.32727039e-01f, 2.61029601e-01f, 0.00000000e+00f, 2.71141976e-01f, 5.78921102e-02f, 5.38662732e-01f, -5.48842967e-01f, -3.73953938e-01f, -1.38641030e-01f, 1.22584276e-01f, -6.04958415e-01f, -1.98208675e-01f, -2.26426661e-01f, -3.85421902e-01f, -5.15887976e-01f, 2.50254959e-01f, -4.73976940e-01f, -1.77550673e-01f, 0.00000000e+00f, -5.05078673e-01f, 2.53808737e-01f, -3.06366682e-01f, -2.94566214e-01f, -2.78427571e-01f, -5.69500625e-01f, -6.64157450e-01f, -2.07448810e-01f, -3.91451389e-01f, -2.67158717e-01f, -3.38365734e-02f, -1.20374881e-01f, -2.80758888e-01f, -3.51212531e-01f, 2.52490312e-01f, -0.00000000e+00f, 1.89457536e-01f, 3.98359358e-01f, -3.78423274e-01f, 7.02040968e-03f, 5.41603565e-01f, -1.55099139e-01f, 2.80332863e-02f, 6.85732737e-02f, 1.04231052e-01f, -4.35485870e-01f, 1.80510610e-01f, 8.68713930e-02f, 1.43562615e-01f, -5.09717762e-02f, -5.32934517e-02f, 0.00000000e+00f, 4.08304900e-01f, -7.95925438e-01f, 2.61917084e-01f, 4.64328974e-01f, 4.20544595e-01f, -3.99301022e-01f, 4.26384211e-01f, -4.34204154e-02f, 8.00338462e-02f, 5.33506930e-01f, -4.23339516e-01f, 1.03527851e-01f, 3.65216762e-01f, -1.81815505e-01f, 2.35479236e-01f, 0.00000000e+00f, -7.22680569e-01f, -7.68719316e-01f, 2.81422347e-01f, -5.93062639e-02f, 1.74805611e-01f, 1.19451314e-01f, -3.88192944e-02f, -3.82871985e-01f, -1.67732611e-01f, 4.40875947e-01f, 4.18735147e-01f, -6.05112240e-02f, -3.80781353e-01f, -4.66952711e-01f, -5.60638644e-02f, -0.00000000e+00f, -4.59533155e-01f, 1.33940518e-01f, 2.50028163e-01f, 2.60020867e-02f, -3.35742831e-01f, -3.63292694e-01f, 3.12835068e-01f, -1.14611439e-01f, -3.36639583e-01f, -2.17455849e-01f, -7.62937903e-01f, -4.18185025e-01f, 5.12379944e-01f, -3.34452689e-01f, -1.29991740e-01f, -0.00000000e+00f, -4.18999642e-01f, 6.15327023e-02f, -2.27887541e-01f, 5.20382449e-02f, 4.96497035e-01f, 1.10103518e-01f, -3.79169852e-01f, -8.68764341e-01f, 2.23530933e-01f, 3.93795699e-01f, 2.73228139e-02f, 2.62657046e-01f, -3.75124633e-01f, 1.69837177e-01f, -1.25881851e-01f, 0.00000000e+00f, -8.30356836e-01f, 1.61142141e-01f, -3.88326615e-01f, -4.95070755e-01f, 3.20099920e-01f, 1.55976847e-01f, -8.60879421e-01f, -4.23216671e-01f, 2.33046517e-01f, -8.44055340e-02f, 1.59527749e-01f, 1.68663949e-01f, -8.31079245e-01f, 2.10294858e-01f, 6.12215340e-01f, -0.00000000e+00f, -2.01681461e-02f, -1.85160577e-01f, 2.42115390e-02f, 3.58410001e-01f, -5.08385003e-01f, 3.61586869e-01f, -3.57079476e-01f, 2.15216115e-01f, 1.66803449e-02f, 3.18220705e-01f, 5.05643845e-01f, -1.09603441e+00f, 3.63638312e-01f, 8.65843594e-01f, -2.04322070e-01f, 0.00000000e+00f, 8.00979257e-01f, -1.24279194e-01f, 8.23770702e-01f, 4.75162536e-01f, -3.27120900e-01f, -1.28140032e-01f, 7.08124757e-01f, 3.44096154e-01f, -3.69699784e-02f, 4.87487137e-01f, -1.19553709e+00f, -6.71989083e-01f, 1.00292206e+00f, -6.73976094e-02f, 4.59974468e-01f, 0.00000000e+00f, -6.80597305e-01f, -6.82788864e-02f, -1.81422517e-01f, -1.40954196e-01f, 6.06373837e-03f, 7.49151111e-02f, 1.22950390e-01f, -4.70074803e-01f, -1.35210469e-01f, 5.53995013e-01f, 3.29069167e-01f, -4.44129139e-01f, 1.32865757e-01f, 4.80132192e-01f, -1.50343105e-01f, 0.00000000e+00f, 1.19718917e-01f, -3.21011603e-01f, 4.41827059e-01f, -1.19928159e-01f, -1.41180893e-02f, -1.00677282e-01f, 5.22836708e-02f, -2.95163542e-01f, 3.39740552e-02f, 3.87232564e-02f, -4.26434055e-02f, 7.42596537e-02f, 4.05936211e-01f, 3.66604596e-01f, 3.16493601e-01f, -0.00000000e+00f, 6.59696162e-01f, -1.13340333e-01f, 9.09717530e-02f, 4.85499173e-01f, -2.86387563e-01f, -1.36514425e-01f, 7.05868542e-01f, 6.24290228e-01f, -6.86033741e-02f, 2.20881224e-01f, -4.23503429e-01f, -3.80400628e-01f, 5.13247669e-01f, -1.30173132e-01f, 5.17675161e-01f, 0.00000000e+00f, -5.14582694e-01f, 1.83116493e-03f, 1.90455139e-01f, -5.00105143e-01f, 6.97938129e-02f, 2.79622376e-01f, -8.15668982e-03f, -6.87971592e-01f, 7.81538710e-02f, 2.41140485e-01f, 3.52774084e-01f, 1.22277141e-01f, 2.58804619e-01f, -4.17558491e-01f, -1.17873341e-01f, 0.00000000e+00f, 2.32232794e-01f, 1.36866286e-01f, 1.63587078e-01f, 1.08023934e-01f, 5.17967641e-01f, 3.06377232e-01f, 2.29458977e-02f, 1.88544109e-01f, 1.56910032e-01f, -3.09955269e-01f, 7.92192936e-01f, 3.91275615e-01f, 1.51098698e-01f, 0.00000000e+00f, 1.45816602e-35f, 0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, -2.56742058e-11f, -0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, -2.90811058e-34f, 0.00000000e+00f, -0.00000000e+00f, -2.51837755e-36f, 0.00000000e+00f, -0.00000000e+00f, -8.80334929e-19f, -6.50356160e-05f, -2.09481368e-04f, -0.00000000e+00f, -8.81104188e-06f, -5.76435850e-05f, 2.01773495e-04f, 7.21249598e-05f, 7.63313801e-05f, 3.32367272e-05f, -4.46439735e-05f, 7.77321620e-05f, 2.83995178e-04f, 4.14662791e-05f, -7.18938225e-07f, 6.67741187e-05f, 1.32520660e-03f, 5.03649592e-01f, 2.79490687e-02f, -0.00000000e+00f, 8.80855918e-01f, -9.35174584e-01f, 6.13843322e-01f, 4.56643254e-01f, -2.51806051e-01f, 2.51104772e-01f, 6.25103354e-01f, 5.33080399e-01f, -2.59695705e-02f, 9.01894748e-01f, -8.79858494e-01f, -3.81073914e-02f, 6.18513107e-01f, 1.78055584e-01f, -1.23299800e-01f, -0.00000000e+00f, -1.16590947e-01f, 3.11521351e-01f, 5.26348650e-01f, -1.46636218e-01f, -6.22013450e-01f, 6.33575767e-02f, 6.34913146e-02f, -2.78955251e-01f, -4.67924148e-01f, 1.58448845e-01f, -3.77033621e-01f, -6.84564531e-01f, -5.80496155e-02f, -6.49613917e-01f, 2.13272676e-01f, -0.00000000e+00f, -4.36477035e-01f, 3.28359008e-01f, -2.53318757e-01f, -1.62253931e-01f, 1.48112085e-02f, 7.66886100e-02f, -1.03151232e-01f, -7.32810050e-02f, 1.42378703e-01f, 3.39469671e-01f, 1.57283545e-01f, 1.66841686e-01f, -3.07655394e-01f };
static const float TINYML_B1[16] = { 2.49695569e-01f, 2.51400113e-01f, -3.44359636e-01f, 1.45481974e-01f, -4.08230662e-01f, -1.26456022e-01f, 3.58064286e-02f, -1.14615478e-01f, 6.22127205e-02f, 6.26336455e-01f, 4.04401809e-01f, -1.49651051e-01f, 1.28107931e-04f, -3.57342511e-01f, -1.86702132e-01f, 1.90259025e-01f };
static const float TINYML_W2[64] = { 1.67849255e+00f, -1.80098581e+00f, 2.77104884e-01f, 1.58282295e-01f, -2.30530292e-01f, 5.20719349e-01f, 6.01686239e-01f, -9.01011884e-01f, -0.00000000e+00f, -0.00000000e+00f, -0.00000000e+00f, 0.00000000e+00f, 4.63603735e-01f, -3.43727827e-01f, -2.58515620e+00f, 3.09116691e-01f, 1.42483175e-01f, -1.00715744e+00f, -4.20152657e-02f, 6.20824695e-01f, 6.55385315e-01f, 4.79147583e-01f, -1.40905952e+00f, -2.95637548e-01f, -8.49493623e-01f, 8.74468267e-01f, -8.94402564e-01f, 1.67670906e-01f, -7.36672044e-01f, -3.94313216e-01f, 5.50909996e-01f, 5.56413710e-01f, -2.40460085e-03f, -1.23514271e+00f, 1.78884909e-01f, 5.62317610e-01f, 7.40082622e-01f, 7.05172837e-01f, -1.35998106e+00f, 6.83641210e-02f, -1.14673913e+00f, 7.09485054e-01f, -6.15349591e-01f, 2.92552441e-01f, -6.55381978e-02f, -6.47225320e-01f, -2.84241349e-01f, 3.30888182e-01f, -9.77959991e-01f, 5.70282221e-01f, -4.41168010e-01f, -2.40866944e-01f, -1.61510751e-01f, -7.42676079e-01f, 1.19867206e+00f, -9.27402794e-01f, -2.51918554e-01f, -8.31560194e-01f, 6.25927448e-01f, 7.36957788e-01f, 6.54557586e-01f, 3.86471629e-01f, -2.16531873e+00f, -4.82241422e-01f };
static const float TINYML_B2[4] = { 2.15078145e-01f, -6.27923489e-01f, -1.72995683e-02f, -8.72976184e-02f };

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
