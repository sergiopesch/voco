//! Immutable state and meter PNGs survive delayed desktop readers.
use image::ImageEncoder;
use std::{
    fs,
    io::Write,
    os::unix::fs::{DirBuilderExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

pub struct TrayIcons(PathBuf);

pub const METER_FRAMES: usize = 64;

const PROCESSING: &[u8] = include_bytes!("../../public/tray/processing.png");
/// A badge for every visual state but listening, which the meter frames show.
/// Status belongs to the badge; the microphone stays silver in every state.
const STATE_ICONS: [(&str, &[u8]); 3] = [
    (
        "not-ready",
        include_bytes!("../../public/tray/not-ready.png"),
    ),
    ("ready", include_bytes!("../../public/tray/ready.png")),
    ("processing", PROCESSING),
];

/// The image the tray library writes for itself before VOCO selects a state icon.
pub fn startup_icon() -> image::ImageResult<image::RgbaImage> {
    image::load_from_memory_with_format(PROCESSING, image::ImageFormat::Png)
        .map(|icon| icon.to_rgba8())
}

/// Fast attack and a short release smooth measured volume without inventing activity.
#[derive(Default)]
pub struct MeterEnvelope(f64);

impl MeterEnvelope {
    pub fn step(&mut self, level: f64, elapsed: f64, animate: bool) -> usize {
        let target = if level.is_finite() {
            level.clamp(0.0, 1.0)
        } else {
            0.0
        };
        let tau = if target > self.0 { 0.035 } else { 0.12 };
        self.0 = if animate {
            self.0 + (target - self.0) * (1.0 - (-elapsed.max(0.0) / tau).exp())
        } else {
            target
        };
        (self.0 * (METER_FRAMES - 1) as f64).round() as usize
    }
}

/// The bars' silver, and the graphite edge round each. A light panel swallows
/// the silver alone (1.1:1 on most), a dark one the edge alone.
const SILVER: [u8; 3] = [223, 227, 233];
const GRAPHITE: [u8; 3] = [24, 27, 33];
const BAR_RADIUS: f64 = 1.75;
/// A whole pixel when the panel scales the icon to 16px.
const EDGE: f64 = 2.0;

fn meter_rgba(frame: usize) -> Vec<u8> {
    let level = frame.min(METER_FRAMES - 1) as f64 / (METER_FRAMES - 1) as f64;
    // Five thicker bars remain distinct when the panel scales to a 16px icon.
    let weights = [0.45, 0.8, 1.0, 0.8, 0.45];
    let mut rgba = vec![0; 32 * 32 * 4];
    // Supersample rounded ends; fractional heights keep quiet speech legible.
    for (index, pixel) in rgba.as_chunks_mut::<4>().0.iter_mut().enumerate() {
        let (x, y) = (index % 32, index / 32);
        let (mut silver, mut graphite) = (0, 0);
        for sample in 0..16 {
            let sample_x = x as f64 + (f64::from(sample % 4) + 0.5) / 4.0;
            let sample_y = y as f64 + (f64::from(sample / 4) + 0.5) / 4.0;
            let nearest_squared = weights
                .iter()
                .enumerate()
                .map(|(bar, weight)| {
                    let half_height = (3.5 + 23.0 * level * weight) / 2.0;
                    let dx = sample_x - (4.0 + bar as f64 * 6.0);
                    let dy = (sample_y - 16.0).abs();
                    let end = (dy - (half_height - BAR_RADIUS)).max(0.0);
                    dx * dx + end * end
                })
                .fold(f64::INFINITY, f64::min);
            if nearest_squared <= BAR_RADIUS.powi(2) {
                silver += 1;
            } else if nearest_squared <= (BAR_RADIUS + EDGE).powi(2) {
                graphite += 1;
            }
        }
        let coverage = silver + graphite;
        if coverage > 0 {
            for (channel, value) in pixel[..3].iter_mut().enumerate() {
                let sum =
                    u32::from(SILVER[channel]) * silver + u32::from(GRAPHITE[channel]) * graphite;
                *value = (sum / coverage) as u8;
            }
            pixel[3] = (coverage * 255 / 16) as u8;
        }
    }
    rgba
}

impl TrayIcons {
    /// Runs once, in the runtime directory whose single-instance lock this
    /// process holds. Managed state is never dropped, so every earlier VOCO
    /// left its icons there, and none of them can still be advertised.
    pub fn new(root: &Path) -> Result<Self, Box<dyn std::error::Error>> {
        if let Ok(entries) = fs::read_dir(root) {
            for entry in entries.flatten() {
                // Best effort: a directory that stays only moves this launch to
                // the next name.
                if entry.file_name().to_string_lossy().starts_with("tray-")
                    && entry.file_type().is_ok_and(|kind| kind.is_dir())
                {
                    let _ = fs::remove_dir_all(entry.path());
                }
            }
        }
        for sequence in 0..100 {
            let path = root.join(format!("tray-{}-{sequence}", std::process::id()));
            match fs::DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => {
                    let icons = Self(path);
                    for (name, bytes) in STATE_ICONS {
                        fs::OpenOptions::new()
                            .write(true)
                            .create_new(true)
                            .mode(0o600)
                            .open(icons.path(name))?
                            .write_all(bytes)?;
                    }
                    for frame in 0..METER_FRAMES {
                        let file = fs::OpenOptions::new()
                            .write(true)
                            .create_new(true)
                            .mode(0o600)
                            .open(icons.meter_path(frame))?;
                        image::codecs::png::PngEncoder::new(file).write_image(
                            &meter_rgba(frame),
                            32,
                            32,
                            image::ExtendedColorType::Rgba8,
                        )?;
                    }
                    return Ok(icons);
                }
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error.into()),
            }
        }
        Err("Could not create a private tray icon directory".into())
    }

    pub fn path(&self, name: &str) -> PathBuf {
        self.0.join(format!("{name}.png"))
    }
    pub fn directory(&self) -> &Path {
        &self.0
    }
    pub fn meter_path(&self, frame: usize) -> PathBuf {
        self.path(&format!("meter-{:02}", frame.min(METER_FRAMES - 1)))
    }
}

// Runs only when startup fails; the next launch removes what an exit leaves.
impl Drop for TrayIcons {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn measured_levels_attack_quickly_and_settle_to_silence() {
        let mut meter = MeterEnvelope::default();
        assert_eq!(meter.step(0.0, 0.033, true), 0);
        let rising = meter.step(1.0, 0.033, true);
        assert!(rising > 30 && rising < 63);
        assert!(meter.step(1.0, 0.067, true) >= 59);
        assert!(meter.step(0.0, 0.033, true) < 59);
        for _ in 0..20 {
            meter.step(0.0, 0.033, true);
        }
        assert_eq!(meter.step(0.0, 0.033, true), 0);
        assert_eq!(meter.step(f64::NAN, 1.0, false), 0);
        assert_eq!(meter.step(4.0, 0.0, false), 63);
    }

    #[test]
    fn tray_assets_are_square_and_keep_the_microphone_stable() {
        // Panels scale the 32 px badges down; every state must stay apart.
        for size in [16, 24, 32] {
            let icons: Vec<_> = STATE_ICONS
                .iter()
                .map(|(_, bytes)| {
                    let icon = image::load_from_memory_with_format(bytes, image::ImageFormat::Png)
                        .expect("generated tray icon should decode");
                    assert_eq!((icon.width(), icon.height()), (32, 32));
                    icon.resize(size, size, image::imageops::FilterType::Lanczos3)
                        .to_rgba8()
                        .into_raw()
                })
                .collect();
            for (index, pixels) in icons.iter().enumerate() {
                assert_eq!(pixels.len(), (size * size * 4) as usize);
                let (rgba, _) = pixels.as_chunks::<4>();
                assert!(rgba.iter().any(|pixel| pixel[3] == 0));
                assert!(rgba.iter().any(|pixel| pixel[3] == 255));
                for prior in &icons[..index] {
                    assert_ne!(
                        pixels, prior,
                        "Every tray state must remain visually distinct"
                    );
                    assert!(
                        rgba.iter()
                            .zip(prior.as_chunks::<4>().0)
                            .any(|(pixel, other)| pixel[3] != other[3]),
                        "State outlines must differ independently of color"
                    );
                }
                // Lanczos resampling spreads the lower-right badge boundary.
                // Compare the upper microphone, safely outside that filter support.
                assert_eq!(
                    &pixels[..(size * (size * 2 / 5) * 4) as usize],
                    &icons[0][..(size * (size * 2 / 5) * 4) as usize]
                );
            }
        }
        let startup = startup_icon().expect("generated tray icon should decode");
        assert_eq!(startup.dimensions(), (32, 32));
    }

    #[test]
    fn startup_replaces_earlier_icons_and_keeps_their_neighbours() {
        use std::os::unix::fs::{symlink, PermissionsExt};
        let root = std::env::temp_dir().join(format!(
            "voco-tray-icons-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        let stale = root.join("tray-1-0");
        fs::create_dir(&stale).unwrap();
        fs::write(stale.join("ready.png"), b"").unwrap();
        fs::write(root.join("instance.lock"), b"").unwrap();
        let outside = root.join("outside");
        fs::create_dir(&outside).unwrap();
        symlink(&outside, root.join("tray-2-0")).unwrap();

        let icons = TrayIcons::new(&root).unwrap();
        assert!(!stale.exists());
        assert!(root.join("instance.lock").exists());
        assert!(root.join("tray-2-0").is_symlink() && outside.is_dir());
        let directory = icons.directory().to_path_buf();
        let mode = |path: &Path| fs::metadata(path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode(&directory), 0o700);
        let files: Vec<_> = fs::read_dir(&directory)
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .collect();
        assert_eq!(files.len(), STATE_ICONS.len() + METER_FRAMES);
        assert!(files.iter().all(|file| mode(file) == 0o600));
        // A failed startup drops the icons together with their directory.
        drop(icons);
        assert!(!directory.exists());
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn volume_frames_are_distinct_bounded_and_transparent() {
        let frames: Vec<_> = (0..METER_FRAMES).map(meter_rgba).collect();
        assert!(frames.windows(2).all(|pair| pair[0] != pair[1]));
        let ink = |pixels: &[u8]| {
            let (rgba, _) = pixels.as_chunks::<4>();
            rgba.iter().map(|pixel| u64::from(pixel[3])).sum::<u64>()
        };
        assert!(frames.windows(2).all(|pair| ink(&pair[0]) < ink(&pair[1])));
        for frame in frames {
            assert_eq!(frame.len(), 4096);
            assert_eq!(&frame[..4], &[0; 4]);
        }
    }

    /// WCAG's least contrast for a sign, for each bar at the sizes panels use,
    /// on the panel colours of Xfce, MATE and Plasma, light and dark.
    #[test]
    fn every_bar_shows_on_a_light_panel_and_a_dark_one() {
        let luminance = |pixel: image::Rgb<u8>| {
            let linear = pixel.0.map(|value| {
                let value = f64::from(value) / 255.0;
                if value <= 0.04045 {
                    value / 12.92
                } else {
                    ((value + 0.055) / 1.055).powf(2.4)
                }
            });
            0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
        };
        for panel in [
            [255, 255, 255],
            [246, 245, 243],
            [239, 240, 241],
            [212, 212, 212],
            [53, 53, 53],
            [49, 54, 59],
            [0, 0, 0],
        ] {
            let behind = luminance(image::Rgb(panel));
            for frame in [0, 8, 24, METER_FRAMES - 1] {
                let icon = image::RgbaImage::from_raw(32, 32, meter_rgba(frame)).unwrap();
                let shown = image::RgbImage::from_fn(32, 32, |x, y| {
                    let pixel = icon.get_pixel(x, y);
                    let alpha = u32::from(pixel[3]);
                    image::Rgb([0, 1, 2].map(|channel| {
                        let over = u32::from(pixel[channel]) * alpha;
                        ((over + u32::from(panel[channel]) * (255 - alpha)) / 255) as u8
                    }))
                });
                for size in [16, 22, 24, 32, 48] {
                    let scaled = image::imageops::resize(
                        &shown,
                        size,
                        size,
                        image::imageops::FilterType::Triangle,
                    );
                    for bar in 0..5 {
                        let left = (1 + bar * 6) * size / 32;
                        let right = (7 + bar * 6) * size / 32;
                        let contrast = (left..right)
                            .flat_map(|x| (0..size).map(move |y| (x, y)))
                            .map(|(x, y)| luminance(*scaled.get_pixel(x, y)))
                            .map(|drawn| (drawn.max(behind) + 0.05) / (drawn.min(behind) + 0.05))
                            .fold(1.0, f64::max);
                        assert!(
                            contrast >= 3.0,
                            "bar {bar} of frame {frame} at {size}px on {panel:?}: {contrast:.2}:1"
                        );
                    }
                }
            }
        }
    }
}
