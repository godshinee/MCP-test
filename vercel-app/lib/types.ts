export interface WaveDataPoint {
  datetime: string;
  wave_height: number | null;
  max_wave: number | null;
  wind_speed: number | null;
  wind_dir: number | null;
  wave_period: number | null;
  water_temp: number | null;
}

export interface TideDataPoint {
  datetime: string;
  tide_level: number | null;
  khoa_prediction: number | null;
}

export interface WaveStation {
  id: string;
  name: string;
  lat: number;
  lon: number;
}

export interface TideStation {
  id: string;
  name: string;
  lat: number;
  lon: number;
  group: number;
  region: string;
}

export interface MetricData {
  label: string;
  value: string;
  unit?: string;
}

// --- Prediction types ---

export interface PredictionPoint {
  datetime: string;
  pred: number;
  actual?: number;
}

export interface WavePredictionResponse {
  available: boolean;
  error?: string;
  obs_times?: string[];
  obs_waves?: number[];
  obs_wind_speeds?: (number | null)[];
  obs_wind_dirs?: (number | null)[];
  retro?: Record<string, PredictionPoint[]>;
  future?: Record<string, PredictionPoint[]>;
  per_step_errors?: Record<string, number[]>;
  retro_mae?: Record<string, number>;
}

export interface TidePredictionResponse {
  available: boolean;
  error?: string;
  obs_times?: string[];
  obs_tides?: number[];
  retro?: PredictionPoint[];
  future?: PredictionPoint[];
  per_step_errors?: number[];
  retro_mae?: number;
}
