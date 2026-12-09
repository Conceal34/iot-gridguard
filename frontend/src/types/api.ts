export interface ReadingOut {
  id: number;
  device_id: string;
  timestamp: string;
  seq: number | null;
  uptime_ms: number | null;
  ok: boolean;
  event: string | null;
  voltage: number | null;
  current: number | null;
  power: number | null;
  energy: number | null;
  frequency: number | null;
  power_factor: number | null;
  corrected_power: number | null;
  data_quality: string;
  event_label: string | null;
}

export interface InferenceSummaryOut {
  reading_id: number;
  device_id: string;
  evaluated_at: string;
  is_anomaly: boolean;
  sensor_fault: boolean;
  anomaly_score: number | null;
  event_category: string;
  detection_method: string;
  model_version: string;
  experimental: boolean;
  explanation: string;
}

export interface LatestReadingOut {
  reading: ReadingOut;
  inference: InferenceSummaryOut | null;
}

export interface FeatureContributionOut {
  feature: string;
  observed: number;
  baseline_mean: number;
  z_score: number;
  direction: string;
  display_name?: string | null;
  unit?: string | null;
  regime?: string | null;
  score_delta?: number | null;
}

export interface AnomalyEventOut {
  id: number;
  reading_id: number;
  device_id: string;
  event_timestamp: string;
  event_category: string;
  detection_method: string;
  severity: string;
  anomaly_score: number | null;
  model_version: string | null;
  confirmed_label: string | null;
  explanation: string;
  triggered_rules: string[];
  feature_contributions: FeatureContributionOut[];
  supporting_reading: ReadingOut | null;
}

export interface DeviceSummaryOut {
  device_id: string;
  name: string;
  location: string | null;
  firmware_version: string | null;
  connectivity_status: string;
  sensor_status: string;
  last_seen_at: string | null;
  last_seq: number | null;
  last_uptime_ms: number | null;
  last_data_quality: string | null;
  packet_loss_count: number;
  power_reset_count: number;
  buffered_dropped_total: number;
}

export interface MetricStatsOut {
  count: number;
  mean: number | null;
  std: number | null;
  min: number | null;
  max: number | null;
}

export interface AnalyticsSummaryOut {
  device_id: string | null;
  total_readings: number;
  valid_readings: number;
  sensor_error_readings: number;
  anomaly_events_count: number;
  voltage: MetricStatsOut;
  current: MetricStatsOut;
  power: MetricStatsOut;
  energy_latest_kwh: number | null;
  frequency: MetricStatsOut;
  power_factor: MetricStatsOut;
}

export interface MLStatusOut {
  rule_detector: { available: boolean; version?: string };
  isolation_forest: {
    available: boolean;
    version?: string | null;
    experimental?: boolean;
    training_samples?: number;
    trained_at_utc?: string | null;
  };
  random_forest: {
    available: boolean;
    version?: string | null;
    classes?: string[];
  };
  recorded_versions: Array<{
    model_name: string;
    model_version: string;
    experimental: boolean;
    training_samples: number;
    created_at: string;
  }>;
}

export interface MLPredictOut {
  is_anomaly: boolean;
  sensor_fault: boolean;
  anomaly_score: number | null;
  event_category: string;
  detection_method: string;
  severity: string;
  model_version: string;
  experimental: boolean;
  triggered_rules: string[];
  explanation: string;
  feature_contributions: FeatureContributionOut[];
}

export interface HealthOut {
  status: string;
  service: string;
  version: string;
  timestamp_utc: string;
  database: string;
  ml_isolation_forest_available: boolean;
}
