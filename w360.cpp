#include <algorithm>
#include <cmath>
using namespace std;
using B = unsigned char;
void weights(double t, double *w) {
  w[0] = -.5 * t * (1 - t) * (1 - t);
  w[3] = -.5 * t * t * (1 - t);
  w[1] = 1 - 2.5 * t * t + 1.5 * t * t * t;
  w[2] = 1 - w[0] - w[1] - w[3];
}
extern "C" void render(B *src, int W, B *out, int N, const double *lens,
                       const double *shift, double pitch, double roll,
                       int start, int end) {
  double sc = W / 15520., cp = cos(pitch), sp = sin(pitch), cr = cos(roll),
         sr = sin(roll);
  for (int y = start; y < end; y++) {
    double lat = (y + .5 - N / 4) * 2 * M_PI / N;
    for (int x = 0; x < N; x++) {
      double lon = (x + .5 - N / 2) * 2 * M_PI / N;
      double a = cos(lat) * sin(lon), b = sin(lat), c = cos(lat) * cos(lon);
      double d = cp * b + sp * c, Z = cp * c - sp * b, X = cr * a - sr * d,
             Y = sr * a + cr * d;
      double t = atan2(Y, X), q = asin(clamp(Z, -1., 1.)),
             u = (t < 0 ? t + 2 * M_PI : t) * 6000 / M_PI;
      int k = min(11999, int(u));
      double h = u - k;
      double dr = shift[k * 2] * (1 - h) + shift[k * 2 + 2] * h,
             dt = shift[k * 2 + 1] * (1 - h) + shift[k * 2 + 3] * h;
      double blend = clamp(
          .5 + q * (0.5 / (0.009 + 0.074 * clamp((-Y - .25) * 5., 0., 1.) +
                           0.068 * clamp((Y - .6) * 6., 0., 1.))),
          0., 1.);
      blend = blend * blend * (3 - 2 * blend);
      double rgb[3] = {};
      for (int j = 0; j < 2; j++) {
        double wt = j ? 1 - blend : blend;
        if (!wt)
          continue;
        const double *L = lens + 8 * j;
        double sign = j ? -1 : 1, angle = M_PI / 2 - sign * q;
        auto radius = [&](double v) {
          double s = v * v;
          return L[1] * v *
                 (1 + s * (L[4] + s * (L[5] + s * (L[6] + s * L[7]))));
        };
        double r = radius(sin(angle) / (L[0] + cos(angle)));
        // Fade the measured offset to zero towards each optical axis.
        double f = pow(sin(angle), 4);
        r += (3550 + dr * .5 - radius(1 / L[0])) * f;
        double phi = t + sign * dt * M_PI / 12000 * f;
        double px = (L[2] + sign * r * cos(phi) + .5) * sc - .5,
               py = (L[3] + r * sin(phi) + .5) * sc - .5;
        int ix = clamp(int(px), 1, W - 3), iy = clamp(int(py), 1, W / 2 - 3);
        double wx[4], wy[4];
        weights(clamp(px - ix, 0., 1.), wx);
        weights(clamp(py - iy, 0., 1.), wy);
        for (int l = 0; l < 4; l++) {
          B *p = src + ((iy + l - 1) * W + ix - 1) * 3;
          for (int m = 0; m < 3; m++)
            rgb[m] += wt * wy[l] *
                      (wx[0] * p[m] + wx[1] * p[m + 3] + wx[2] * p[m + 6] +
                       wx[3] * p[m + 9]);
        }
      }
      for (int m = 0; m < 3; m++)
        out[(y * N + x) * 3 + m] = clamp(int(rgb[m] + .5), 0, 255);
    }
  }
}
