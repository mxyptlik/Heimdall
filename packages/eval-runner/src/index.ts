// @heimdall/eval-runner entrypoint (T041). Re-exports the runner surface;
// the CLI lives in cli.ts and is exposed via the heimdall-eval bin.
export { loadInputs, readJsonFile } from './config.js';
export type { ConfigError, LoadedInputs, SplitsFile } from './config.js';
export {
  calibrate,
  choiceMetrics,
  datasetSha256,
  latencySummary,
  loadCalibrationDataset,
  noulMetrics,
  percentile,
  proposeNoulThreshold,
  renderCalibrationJson,
  renderCalibrationMarkdown,
  renderThresholdsJson,
  validateCalibrationConfig,
  validateCalibrationDataset,
  validateThresholdsArtifact,
  wilsonLowerBound,
} from './calibration.js';
export type {
  CalibrationCase,
  CalibrationConfig,
  CalibrationDataset,
  CalibrationReport,
  CalibrationResult,
  CalibrationTargets,
  ChoiceCalibrationCase,
  ChoiceMetrics,
  ClassifierThresholdsArtifact,
  LanguageSlice,
  LatencySummary,
  NoulCalibrationCase,
  NoulMetrics,
  NoulProposal,
  ObservationKind,
  QuestionCalibration,
  ThresholdsBinding,
} from './calibration.js';
export { enforceSplits, ranSplits } from './splits.js';
export {
  analyzeAblation,
  FORBIDDEN_ABLATION_TERMS,
  loadAblationDataset,
  loadAblationObservations,
  renderAblationJson,
  renderAblationMarkdown,
  validateAblationConfig,
  validateAblationDataset,
  validateAblationObservations,
} from './ablation.js';
export type {
  AblationAggregate,
  AblationCandidateFixture,
  AblationConfig as AblationConfigEntry,
  AblationConfigFile,
  AblationDataset,
  AblationFeatureDecision,
  AblationMode,
  AblationObservations,
  AblationOutcome,
  AblationReport,
  AblationTargets,
  AblationTask,
  AblationTaskRow,
  AblationVerdict,
  RelevanceSource,
  SelectionObservation,
} from './ablation.js';
export { addSpend, atOrAbove, divideTotals, renderTotals, spendForUsage } from './money.js';
export type { SpendResult } from './money.js';
export { executeCheck, materializeWorkspace, runCheck, checkLabel } from './checks.js';
export type { CheckOutcome, CheckResult } from './checks.js';
export { createStubGateway } from './stub.js';
export type { StubCall, StubGateway } from './stub.js';
export { runEvaluation } from './runner.js';
export type { RunnerOptions } from './runner.js';
export {
  canonicalJson,
  renderReportJson,
  renderReportMarkdown,
  writeReportFiles,
} from './report.js';
export {
  ESTIMATOR_CONFIDENCE,
  SWITCH_LOSS_MIN_SAMPLES,
  estimateTaskCost,
  evaluateEstimator,
  fitEstimator,
  loadTraceDataset,
  observationsFromReport,
  renderEstimatorJson,
  renderEstimatorMarkdown,
  renderEvaluationJson,
  renderEvaluationMarkdown,
  splitTraceDataset,
  validateEstimatorConfig,
  validateEstimatorParams,
  validateTraceDataset,
} from './task-estimator.js';
export type {
  EstimateOutcome,
  EstimateQuery,
  EstimatorArtifact,
  EstimatorConfigFile,
  EstimatorEvaluation,
  EstimatorParams,
  FamilyEstimate,
  FittedGroup,
  GroupEvaluation,
  ReportConversionInputs,
  TaskObservation,
  TaskTraceDataset,
  TraceAttempt,
  TraceSplit,
} from './task-estimator.js';
export { parseArgs, resolveLiveCreds } from './cli.js';
export type {
  ParsedAblateArgs,
  ParsedArgs,
  ParsedCalibrateArgs,
  ParsedEstimateArgs,
  ParsedGatesArgs,
  ParsedRunArgs,
} from './cli.js';
export {
  evaluateGates,
  gatesFileSha256,
  loadGateFile,
  loadGateMeasurement,
  pairedDifferenceLowerBound,
  renderGateReportJson,
  renderGateReportMarkdown,
  sampleSizeForPairedDifference,
  validateGateFile,
  validateGateMeasurement,
  validateGatesConfig,
  wilsonLowerBoundOneSided,
} from './gates.js';
export type {
  CostGate,
  GateFile,
  GateMeasurement,
  GateReport,
  GateResult,
  GateStatus,
  GatesConfigFile,
  LatencyGate,
  NoRouteGate,
  ProfileGates,
  QualityGate,
  ReliabilityGate,
  StoppingRule,
  ToolRecallGate,
} from './gates.js';
export type {
  AttemptRecord,
  ConfigAggregate,
  EvalBudgets,
  EvalCandidateConfig,
  EvalCheckSpec,
  EvalReport,
  EvalRunConfig,
  EvalSplit,
  EvalTask,
  EvalTaskFamily,
  EvalTaskStatus,
  JudgeVerdict,
  ReplayAttemptScript,
  ReplayCatalogRecord,
  ReplayScripts,
  TaskResult,
} from './types.js';
