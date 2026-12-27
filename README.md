# Insta360 to Google Photos

`insp2gphotos` stitches the two fisheye views in an Insta360 photo into a
full-resolution 360° JPEG you can pan around in Google Photos.

## Supported photos

**Insta360 X6 only** atm. The converter expects a 120 MP HDR `.insp` file with a
15,520 × 7,760 image and a 3,880 × 1,940 HDR gain map. Other cameras, shooting
modes, and videos are unsupported. Tested on Linux with X6 firmware v1.3.59.

## Usage

Mise is the easiest way to get the deps

```sh
mise trust
mise install
mise run insp2gphotos /path/to/photos/
```

You can pass files or folders. Each JPEG is saved beside its original with the suffix swapped from `.insp` to `-stitched.jpg`.

## How it works

The converter reads the camera's lens calibration and motion data to estimate
the horizon. It compares 48 sections of overlap to align the two views, then
projects both the photo and its HDR gain map onto a single 2:1 panorama.
Objects close to the camera can still show a visible seam.

The JPEG uses quality 99 and 4:4:4 color. It retains the color profile, HDR
metadata, and EXIF data (including GPS, if present). Added GPano metadata
tells Google Photos to open the image as a 360° photo.
