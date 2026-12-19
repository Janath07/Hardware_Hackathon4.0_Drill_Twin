// The 10 vibration features, same math as features() in drill.py
#pragma once
#include <math.h>

#define N_FEATURES 10
#define MAX_HOLE 1024   // samples (about 1 s at 1 kHz)
#define NFFT 1024

static const char *FEATURE_NAMES[N_FEATURES] = {
  "RMS", "crest factor", "kurtosis", "energy d1", "energy d2", "energy d3",
  "energy a3", "detail kurtosis", "spectral centroid", "rotation tone"};

static const float DB4_LO[8] = {-0.0105974018f, 0.0328830117f, 0.0308413818f, -0.1870348117f,
                                -0.0279837694f, 0.6308807679f, 0.7148465706f, 0.2303778133f};
static const float DB4_HI[8] = {-0.2303778133f, 0.7148465706f, -0.6308807679f, -0.0279837694f,
                                0.1870348117f, 0.0308413818f, -0.0328830117f, -0.0105974018f};

// One DWT level with mirrored edges. Returns the number of coefficients.
static int dwtStep(const float *x, int n, float *a, float *d) {
  int out = (n + 7) / 2;
  for (int k = 0; k < out; k++) {
    float lo = 0, hi = 0;
    for (int j = 0; j < 8; j++) {
      int i = 2 * k + 1 - j;
      while (i < 0 || i >= n) i = i < 0 ? -i - 1 : 2 * n - 1 - i;
      lo += DB4_LO[j] * x[i];
      hi += DB4_HI[j] * x[i];
    }
    a[k] = lo;
    d[k] = hi;
  }
  return out;
}

static float kurt(const float *x, int n) {
  float m = 0, m2 = 0, m4 = 0;
  for (int i = 0; i < n; i++) m += x[i];
  m /= n;
  for (int i = 0; i < n; i++) {
    float s = (x[i] - m) * (x[i] - m);
    m2 += s;
    m4 += s * s;
  }
  m2 /= n;
  m4 /= n;
  return m4 / (m2 * m2 + 1e-20f);
}

static float sumSq(const float *x, int n) {
  float s = 0;
  for (int i = 0; i < n; i++) s += x[i] * x[i];
  return s;
}

static void fft(float *re, float *im) {
  static float c[NFFT / 2], s[NFFT / 2];
  static bool ready = false;
  if (!ready) {
    for (int i = 0; i < NFFT / 2; i++) {
      c[i] = cosf(-2.0f * (float)M_PI * i / NFFT);
      s[i] = sinf(-2.0f * (float)M_PI * i / NFFT);
    }
    ready = true;
  }
  for (int i = 1, j = 0; i < NFFT; i++) {
    int bit = NFFT >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      float t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (int len = 2; len <= NFFT; len <<= 1) {
    int step = NFFT / len;
    for (int i = 0; i < NFFT; i += len)
      for (int k = 0; k < len / 2; k++) {
        int a = i + k, b = a + len / 2;
        float tr = re[b] * c[k * step] - im[b] * s[k * step];
        float ti = re[b] * s[k * step] + im[b] * c[k * step];
        re[b] = re[a] - tr; im[b] = im[a] - ti;
        re[a] += tr; im[a] += ti;
      }
  }
}

// raw: n samples of x,y,z in MPU6050 counts at +/-8 g (4096 counts = 1 g)
static void computeFeatures(const int16_t *raw, int n, float rpm, float *f) {
  static float x[MAX_HOLE], a1[MAX_HOLE], a2[MAX_HOLE], d[MAX_HOLE], a3[MAX_HOLE];
  static float mag[MAX_HOLE], re[NFFT], im[NFFT], power[NFFT / 2 + 1];
  if (n > MAX_HOLE) n = MAX_HOLE;
  float energy[4] = {0, 0, 0, 0}, kAll = 0, kDetail = 0;
  int len[4] = {0, 0, 0, 0};
  for (int i = 0; i < n; i++) mag[i] = 0;
  for (int k = 0; k <= NFFT / 2; k++) power[k] = 0;

  for (int axis = 0; axis < 3; axis++) {
    float mean = 0;
    for (int i = 0; i < n; i++) mean += raw[3 * i + axis] / 4096.0f;
    mean /= n;
    for (int i = 0; i < n; i++) {
      x[i] = raw[3 * i + axis] / 4096.0f - mean;
      mag[i] += x[i] * x[i];
    }
    kAll = fmaxf(kAll, kurt(x, n));

    len[0] = dwtStep(x, n, a1, d);                 // d = d1
    energy[0] += sumSq(d, len[0]);
    kDetail = fmaxf(kDetail, kurt(d, len[0]));
    len[1] = dwtStep(a1, len[0], a2, d);           // d = d2
    energy[1] += sumSq(d, len[1]);
    kDetail = fmaxf(kDetail, kurt(d, len[1]));
    len[2] = dwtStep(a2, len[1], a3, d);           // d = d3
    energy[2] += sumSq(d, len[2]);
    len[3] = len[2];
    energy[3] += sumSq(a3, len[3]);

    for (int i = 0; i < NFFT; i++) {
      re[i] = i < n ? x[i] * (0.5f - 0.5f * cosf(2.0f * (float)M_PI * i / (n - 1))) : 0;
      im[i] = 0;
    }
    fft(re, im);
    for (int k = 0; k <= NFFT / 2; k++) power[k] += re[k] * re[k] + im[k] * im[k];
  }

  float peak = 0, total = 0;
  for (int i = 0; i < n; i++) {
    total += mag[i];
    peak = fmaxf(peak, sqrtf(mag[i]));
  }
  f[0] = sqrtf(total / n);
  f[1] = peak / f[0];
  f[2] = kAll;
  for (int j = 0; j < 4; j++) f[3 + j] = logf(energy[j] / len[j] + 1e-12f);
  f[7] = kDetail;

  float num = 0, den = 0, best = 0, fr = rpm / 60.0f;
  for (int k = 0; k <= NFFT / 2; k++) {
    float hz = k * 1000.0f / NFFT;
    num += hz * power[k];
    den += power[k];
    if (hz > 0.95f * fr && hz < 1.05f * fr) best = fmaxf(best, power[k]);
  }
  f[8] = num / (den + 1e-20f);
  f[9] = (fr > 0 && fr <= 260) ? logf(best / n + 1e-12f) : 0;
}
