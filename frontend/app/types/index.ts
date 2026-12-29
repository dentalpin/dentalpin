// User types
import type { SUPPORTED_LOCALES } from '~/constants/languages'

export interface User {
  id: string
  email: string
  first_name: string
  last_name: string
  professional_id?: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface ClinicMembership {
  id: string
  user_id: string
  clinic_id: string
  role: 'admin' | 'dentist' | 'hygienist' | 'assistant' | 'receptionist'
}

export interface Cabinet {
  id: string
  clinic_id: string
  name: string
  color: string
  display_order?: number
  is_active?: boolean
}

export interface CabinetCreate {
  name: string
  color: string
  display_order?: number
  is_active?: boolean
}

export interface CabinetUpdate {
  name?: string
  color?: string
  display_order?: number
  is_active?: boolean
}

// In an update, null clears the field; an absent key leaves it unchanged.
export interface ClinicAddress {
  street?: string | null
  city?: string | null
  postal_code?: string | null
  country?: string | null
}

export interface ClinicUpdate {
  name?: string
  tax_id?: string
  legal_name?: string
  address?: ClinicAddress
  phone?: string | null
  email?: string | null
  timezone?: string
  currency?: string
}

export interface OnboardingState {
  dismissed_at?: string | null
  completed_at?: string | null
  skipped?: Record<string, string>
}

export interface Clinic {
  id: string
  name: string
  tax_id: string
  legal_name?: string | null
  address?: Record<string, string>
  phone?: string
  email?: string
  timezone: string
  currency: string
  settings: {
    slot_duration_min?: number
    country?: string
    communication_language?: string
    onboarding?: OnboardingState
    unified_odontogram_enabled?: boolean
    billing?: {
      default_payment_term_days?: number
      invoice_footer_text?: string | null
      bank_account_info?: string | null
    }
  }
  cabinets: Cabinet[]
  created_at: string
  updated_at: string
}

// Auth types
export interface LoginCredentials {
  email: string
  password: string
}

export interface AuthTokens {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface AuthResponse extends AuthTokens {
  user: User
  clinics: Array<{ id: string, name: string, role: string }>
}

export interface MeResponse {
  user: User
  clinics: Array<{ id: string, name: string, role: string }>
  permissions: string[]
}

export type UserRole = 'admin' | 'dentist' | 'hygienist' | 'assistant' | 'receptionist'

// Professional type — members with `is_professional` on their
// membership. Usually dentists/hygienists, but any role qualifies
// (e.g. an admin who also practises).
export interface Professional {
  id: string
  email: string
  first_name: string
  last_name: string
  role: UserRole
}

export interface UserCreate {
  email: string
  // Omitted → account created locked; hand out an invite link instead
  password?: string
  first_name: string
  last_name: string
  role: UserRole
  clinic_id?: string
  // Omitted → backend derives from role (true for dentist/hygienist)
  is_professional?: boolean
  // Colegiado number (optional)
  professional_id?: string | null
}

export interface UserUpdate {
  first_name?: string
  last_name?: string
  email?: string
  role?: UserRole
  is_active?: boolean
  is_professional?: boolean
  // Colegiado number; null or '' clears it, omitted leaves it unchanged
  professional_id?: string | null
}

// Patient types
export interface PatientBillingAddress {
  street?: string
  city?: string
  postal_code?: string
  province?: string
  country?: string
}

export interface SecondaryPhone { number: string, label: string }

export interface Patient {
  id: string
  clinic_id: string
  first_name: string
  last_name: string
  phone?: string
  secondary_phones?: SecondaryPhone[] | null
  email?: string
  date_of_birth?: string
  notes?: string
  status: 'active' | 'archived'
  do_not_contact: boolean
  // Billing fields
  billing_name?: string
  billing_tax_id?: string
  billing_address?: PatientBillingAddress
  billing_email?: string
  has_complete_billing_info: boolean
  created_at: string
  updated_at: string
}

export interface PatientCreate {
  first_name: string
  last_name: string
  phone?: string
  email?: string
  date_of_birth?: string
  notes?: string
  do_not_contact?: boolean
  national_id?: string
  national_id_type?: 'dni' | 'nie' | 'passport'
  // Billing fields
  billing_name?: string
  billing_tax_id?: string
  billing_address?: PatientBillingAddress
  billing_email?: string
}

/**
 * PATCH payload. Every field is optional and an explicit `null` clears the
 * stored value (the backend applies `exclude_unset`), which is why this is
 * not `Partial<PatientCreate>` — create never sends `null`.
 */
export interface PatientUpdate {
  first_name?: string
  last_name?: string
  phone?: string | null
  secondary_phones?: SecondaryPhone[] | null
  email?: string | null
  date_of_birth?: string | null
  notes?: string | null
  status?: 'active' | 'archived'
  do_not_contact?: boolean
  // Billing fields
  billing_name?: string | null
  billing_tax_id?: string | null
  billing_address?: PatientBillingAddress | null
  billing_email?: string | null
}

// Appointment treatment brief (from planned treatment item)
export interface AppointmentTreatmentBrief {
  id: string
  planned_item_id: string
  planned_item_status: 'pending' | 'completed' | 'cancelled'
  catalog_item_id?: string
  internal_code: string
  names: Record<string, string>
  default_price?: number
  default_duration_minutes?: number
  // Dental context
  tooth_number?: number
  surfaces?: string[]
  is_global: boolean
  // Plan info
  plan_id?: string
  plan_number?: string
  // Completion tracking
  completed_in_appointment: boolean
}

// Appointment types
export type AppointmentStatus
  = | 'scheduled'
    | 'confirmed'
    | 'checked_in'
    | 'in_treatment'
    | 'completed'
    | 'cancelled'
    | 'no_show'

export interface AppointmentStatusEvent {
  id: string
  from_status: AppointmentStatus | null
  to_status: AppointmentStatus
  changed_at: string
  changed_by: string | null
  changed_by_name: string | null
  note: string | null
}

export interface AppointmentCabinetEvent {
  id: string
  from_cabinet_id: string | null
  from_cabinet_name: string | null
  to_cabinet_id: string | null
  to_cabinet_name: string | null
  changed_at: string
  changed_by: string | null
  changed_by_name: string | null
  note: string | null
}

export interface Appointment {
  id: string
  clinic_id: string
  patient_id?: string
  professional_id: string
  // Cabinet is optional now (#51): a booked appointment may exist without
  // a cabinet decision until the patient arrives.
  cabinet: string | null
  cabinet_id: string | null
  cabinet_assigned_at: string | null
  cabinet_assigned_by: string | null
  start_time: string
  end_time: string
  treatment_type?: string // Legacy field
  treatments?: AppointmentTreatmentBrief[] // New: treatments from catalog
  status: AppointmentStatus
  current_status_since: string
  color?: string
  created_at: string
  updated_at: string
  patient?: Patient
  professional?: User
  // Populated only on GET /appointments/{id} and after POST transitions.
  history?: AppointmentStatusEvent[] | null
  cabinet_history?: AppointmentCabinetEvent[] | null
}

export interface AppointmentCreate {
  patient_id: string
  recall_id?: string
  professional_id: string
  cabinet?: string | null
  cabinet_id?: string | null
  start_time: string
  end_time: string
  treatment_type?: string // Legacy field
  planned_item_ids?: string[] // List of PlannedTreatmentItem IDs
  color?: string
}

export interface AppointmentUpdate extends Partial<Omit<AppointmentCreate, 'recall_id'>> {
  status?: Appointment['status']
}

// API and module-registry types live in their own files for clarity.
// The barrel re-export below preserves the existing import surface.
export * from './api'
export * from './module'

// User list response (for admin)
export interface UserWithRole extends User {
  role?: UserRole
}

// Odontogram types (matches backend ToothCondition enum).
export type ToothCondition
  = | 'healthy'
    | 'caries'
    | 'filling'
    | 'crown'
    | 'missing'
    | 'root_canal'
    | 'implant'
    | 'extraction_indicated'
    | 'sealant'
    | 'fracture'

export type Surface = 'M' | 'D' | 'O' | 'V' | 'L'
export type ToothType = 'permanent' | 'deciduous'

export interface SurfaceConditions {
  M: ToothCondition
  D: ToothCondition
  O: ToothCondition
  V: ToothCondition
  L: ToothCondition
}

export interface ToothRecord {
  id: string
  patient_id: string
  tooth_number: number
  tooth_type: ToothType
  general_condition: ToothCondition
  surfaces: SurfaceConditions
  notes?: string
  // Positional markers
  is_displaced?: boolean
  is_rotated?: boolean
  displacement_notes?: string
  created_at: string
  updated_at: string
}

export interface OdontogramData {
  patient_id: string
  teeth: ToothRecord[]
  treatments?: Treatment[]
  condition_colors: Record<ToothCondition, string>
  available_conditions: ToothCondition[]
  surfaces: Surface[]
}

export interface SurfaceUpdate {
  surface: Surface
  condition: ToothCondition
}

export interface ToothRecordUpdate {
  general_condition?: ToothCondition
  surface_updates?: SurfaceUpdate[]
  notes?: string
  is_displaced?: boolean
  is_rotated?: boolean
}

export interface BulkToothUpdate {
  tooth_number: number
  general_condition?: ToothCondition
  surface_updates?: SurfaceUpdate[]
  notes?: string
}

export interface OdontogramHistoryEntry {
  id: string
  tooth_number: number
  change_type: string
  surface?: Surface
  old_condition?: ToothCondition
  new_condition?: ToothCondition
  notes?: string
  changed_by: string
  changed_by_name?: string
  changed_at: string
}

// Treatment taxonomy (header + children model, aligned with backend).
// Backend stores 'planned' | 'performed'; the frontend preserves the clinical
// vocabulary 'existing' | 'planned'. useTreatments maps between the two at the
// API boundary.
export type TreatmentStatus = 'existing' | 'planned'
export type TreatmentCategory = 'surface' | 'whole_tooth'
export type TreatmentClinicalCategory = 'diagnostico' | 'restauradora' | 'cirugia' | 'endodoncia' | 'ortodoncia'
export type VisualizationLayer = 'pulp_fill' | 'occlusal_surface' | 'lateral_icon' | 'cenital_pattern'

/** Clinical type (visualization key). Not a billable concept — pricing is in the catalog. */
export type ClinicalType
  // Diagnóstico
  = | 'pulpitis'
    | 'caries'
    | 'incipient_caries'
    | 'pigmentation'
    | 'fracture'
    | 'missing'
    | 'periapical_small'
    | 'periapical_medium'
    | 'periapical_large'
    | 'rotated'
    | 'displaced'
    | 'unerupted'
    // Restauradora
    | 'filling_composite'
    | 'filling_amalgam'
    | 'filling_temporary'
    | 'sealant'
    | 'veneer'
    | 'inlay'
    | 'overlay'
    | 'crown'
    | 'crown_on_implant'
    | 'provisional_crown_on_implant'
    | 'bridge'
    | 'splint'
    // Cirugía
    | 'extraction'
    | 'implant'
    | 'apicoectomy'
    // Endodoncia
    | 'root_canal_full'
    | 'root_canal_two_thirds'
    | 'root_canal_half'
    | 'post'
    | 'root_canal_overfill'
    // Ortodoncia
    | 'bracket'
    | 'tube'
    | 'band'
    | 'attachment'
    | 'retainer'
  // Catch-all written by the migration importer for treatments whose
  // legacy type has no mapping (see migration_import/mappers). Not creatable
  // through the API; the original label lives in `Treatment.notes`.
    | 'migrated'
  // Server-side fallback for global-scope treatments created from catalog
  // items without an odontogram mapping (limpieza, primera visita…). Not
  // creatable explicitly through the API; labels come from catalog names.
    | 'other'

/** @deprecated — kept for gradual migration; prefer ClinicalType. */
export type TreatmentType = ClinicalType

/** Nested per-tooth member of a Treatment. */
export interface TreatmentTooth {
  id: string
  tooth_record_id: string
  tooth_number: number
  role: 'pillar' | 'pontic' | null
  surfaces: Surface[] | null
}

/** Catalog item embedded in Treatment responses. */
export interface TreatmentCatalogItemBrief {
  id: string
  internal_code: string
  names: Record<string, string>
  default_price?: string | null
  default_duration_minutes?: number | null
  is_recurring?: boolean
}

/** Treatment = one clinical act. Bridges, splints and multiple-veneers/crowns are
 *  a single Treatment with several TreatmentTooth entries. Globals have empty teeth. */
export interface Treatment {
  id: string
  clinical_type: ClinicalType
  scope: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  arch?: 'upper' | 'lower' | null
  status: TreatmentStatus
  catalog_item_id?: string | null
  catalog_item?: TreatmentCatalogItemBrief | null
  teeth: TreatmentTooth[]
  recorded_at: string
  performed_at?: string | null
  performed_by?: string | null
  performed_by_name?: string | null
  /** Set only when the recorder differs from the performer. */
  recorded_by?: string | null
  recorded_by_name?: string | null
  price_snapshot?: string | null
  duration_snapshot?: number | null
  vat_rate_snapshot?: string | null
  budget_item_id?: string | null
  notes?: string | null
  source_module: string
  created_at: string
  updated_at: string
}

/** Scope of a Treatment (how it relates to teeth). Derived when omitted for
 *  tooth/multi_tooth; globals must be passed explicitly. */
export type TreatmentScope = 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'

export type Arch = 'upper' | 'lower'

export interface TreatmentToothInput {
  tooth_number: number
  role?: 'pillar' | 'pontic' | null
  surfaces?: Surface[]
}

/** Payload for POST /patients/{id}/treatments. */
export interface TreatmentCreate {
  catalog_item_id?: string
  clinical_type?: ClinicalType
  scope?: TreatmentScope
  arch?: Arch
  tooth_numbers?: number[]
  teeth?: TreatmentToothInput[]
  surfaces?: Surface[]
  status?: TreatmentStatus
  notes?: string
  budget_item_id?: string
  source_module?: string
  performed_by?: string
  performed_request_id?: string
  price?: string
  quoted_price?: string | null
}

/** PUT /treatments/{id} — header-level edits. `surfaces` replaces the
 *  surfaces on every tooth of the treatment (single-tooth surface
 *  treatments like fillings) and triggers a price/duration recompute. */
export interface PerformedTreatmentOptions {
  performedBy?: string | null
  price?: string
  quotedPrice?: string | null
  requestId?: string
  manualProfessional?: boolean
}

export interface TreatmentUpdate {
  status?: TreatmentStatus
  notes?: string
  surfaces?: Surface[]
}

/** UI config for the multi-tooth picker (bridges, splints, multiple veneers/crowns). */
export type TreatmentGroupMode = 'bridge' | 'uniform'

export interface MultiToothTreatmentConfig {
  key: string
  labelKey: string
  mode: TreatmentGroupMode
  selectionMode: 'range' | 'free'
  minTeeth: number
  maxTeeth: number
  requiresSameArch: boolean
  /** Clinical category this multi-tooth treatment belongs to in the TreatmentBar. */
  category: 'restauradora' | 'cirugia' | 'endodoncia' | 'ortodoncia'
}

/** Per-tooth flattened view over a Treatment. Backwards-compatible with the old
 *  ToothTreatment-oriented components (treatment_type + surfaces at top level). */
export interface ToothTreatmentView {
  id: string
  treatment_id: string
  tooth_number: number
  treatment_type: ClinicalType
  clinical_type: ClinicalType
  surfaces: Surface[] | null
  role: 'pillar' | 'pontic' | null
  status: TreatmentStatus
  recorded_at: string
  performed_at?: string | null
  performed_by?: string | null
  performed_by_name?: string | null
  /** Set only when the recorder differs from the performer. */
  recorded_by?: string | null
  recorded_by_name?: string | null
  notes?: string | null
  price_snapshot?: string | null
  catalog_item_id?: string | null
  catalog_item?: TreatmentCatalogItemBrief | null
  source_module: string
  created_at: string
  updated_at: string
  is_multi: boolean
  teeth_count: number
}

export interface ToothRecordWithTreatments extends ToothRecord {
  treatments: Treatment[]
  is_displaced: boolean
  is_rotated: boolean
  displacement_notes?: string
}

// ============================================================================
// Clinical tab (patient record) — mode shared by the patients layer's tab and
// the odontogram layer's <ClinicalModeToggle>.
// ============================================================================

export type ClinicalMode = 'history' | 'diagnosis' | 'plans' | 'appointments'

// ============================================================================
// VAT Type Types
// ============================================================================

export interface VatType {
  id: string
  clinic_id: string
  names: Record<string, string>
  rate: number
  is_default: boolean
  is_active: boolean
  is_system: boolean
  created_at: string
  updated_at: string
}

export interface VatTypeCreate {
  names: Record<string, string>
  rate: number
  is_default?: boolean
}

export interface VatTypeUpdate {
  names?: Record<string, string>
  rate?: number
  is_default?: boolean
  is_active?: boolean
}

export interface VatTypeBrief {
  id: string
  names: Record<string, string>
  rate: number
  is_default: boolean
  is_active: boolean
  is_system: boolean
}

// ============================================================================
// Catalog Types
// ============================================================================

export interface TreatmentCatalogCategory {
  id: string
  clinic_id: string
  parent_id?: string
  key: string
  names: Record<string, string>
  descriptions?: Record<string, string>
  display_order: number
  icon?: string
  is_active: boolean
  is_system: boolean
  created_at: string
  updated_at: string
}

export interface TreatmentCatalogCategoryCreate {
  key: string
  names: Record<string, string>
  descriptions?: Record<string, string>
  parent_id?: string
  display_order?: number
  icon?: string
}

export interface TreatmentCatalogCategoryUpdate {
  key?: string
  names?: Record<string, string>
  descriptions?: Record<string, string>
  parent_id?: string
  display_order?: number
  icon?: string
  is_active?: boolean
}

export interface OdontogramMapping {
  id: string
  odontogram_treatment_type: string
  visualization_rules: VisualizationRuleLayer[]
  visualization_config: Record<string, unknown>
  clinical_category: string
}

/** Rules/config are server-owned (layered JSONB, seeded); omit to preserve them. */
export interface OdontogramMappingCreate {
  odontogram_treatment_type: string
  visualization_rules?: VisualizationRuleLayer[]
  visualization_config?: Record<string, unknown>
  clinical_category: string
}

/** Strategy used by the backend to compute Treatment.price_snapshot from a catalog item. */
export type PricingStrategy = 'flat' | 'per_tooth' | 'per_surface' | 'per_role'

export interface CatalogItemSession {
  id: string
  sequence: number
  labels: Record<string, string>
  default_price: number
}

export interface CatalogItemSessionInput {
  sequence?: number
  labels: Record<string, string>
  default_price: number
}

export interface TreatmentCatalogItem {
  id: string
  clinic_id: string
  category_id: string
  internal_code: string
  names: Record<string, string>
  descriptions?: Record<string, string>
  // Pricing
  default_price?: number
  cost_price?: number
  pricing_strategy?: PricingStrategy
  pricing_config?: Record<string, number> | null
  surface_prices?: Record<string, number> | null
  // Scheduling
  default_duration_minutes?: number
  requires_appointment: boolean
  // Tax - references VatType
  vat_type_id?: string
  vat_type?: VatTypeBrief
  // Treatment characteristics
  treatment_scope: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  is_diagnostic: boolean
  requires_surfaces: boolean
  is_recurring?: boolean
  // Material
  material_notes?: string
  // Status
  is_active: boolean
  is_system: boolean
  deleted_at?: string
  // Timestamps
  created_at: string
  updated_at: string
  // Related
  category?: TreatmentCatalogCategory
  odontogram_mapping?: OdontogramMapping
  sessions?: CatalogItemSession[]
}

export interface TreatmentCatalogItemCreate {
  internal_code: string
  category_id: string
  names: Record<string, string>
  descriptions?: Record<string, string>
  // Pricing
  default_price?: number
  cost_price?: number
  pricing_strategy?: PricingStrategy
  pricing_config?: Record<string, number> | null
  surface_prices?: Record<string, number> | null
  // Scheduling
  default_duration_minutes?: number
  requires_appointment?: boolean
  // Tax - references VatType (uses clinic default if not provided)
  vat_type_id?: string
  // Treatment characteristics
  treatment_scope?: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  is_diagnostic?: boolean
  requires_surfaces?: boolean
  is_recurring?: boolean
  // Material
  material_notes?: string
  // Odontogram mapping
  odontogram_mapping?: OdontogramMappingCreate | null
  // Session template (multi-session billing)
  sessions?: CatalogItemSessionInput[]
}

export interface TreatmentCatalogItemUpdate {
  internal_code?: string
  category_id?: string
  names?: Record<string, string>
  descriptions?: Record<string, string>
  default_price?: number
  cost_price?: number
  pricing_strategy?: PricingStrategy
  pricing_config?: Record<string, number> | null
  surface_prices?: Record<string, number> | null
  default_duration_minutes?: number
  requires_appointment?: boolean
  vat_type_id?: string
  treatment_scope?: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  is_diagnostic?: boolean
  requires_surfaces?: boolean
  is_recurring?: boolean
  material_notes?: string
  is_active?: boolean
  // null removes the mapping; omitted leaves it untouched (#1463)
  odontogram_mapping?: OdontogramMappingCreate | null
  sessions?: CatalogItemSessionInput[]
}

/** Layered visualization rule. Each layer renders on top of the previous. */
export interface VisualizationRuleLayer {
  layer: VisualizationLayer
  icon?: string
  pattern?: string
  color?: string
  kind?: string
  extent?: string
}

export interface OdontogramTreatment {
  id: string
  internal_code: string
  names: Record<string, string>
  default_price?: string | null
  treatment_scope: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  requires_surfaces: boolean
  is_diagnostic: boolean
  is_recurring?: boolean
  // Pricing
  pricing_strategy: PricingStrategy
  pricing_config?: Record<string, number> | null
  surface_prices?: Record<string, number> | null
  // Odontogram specific. Null/empty for unmapped global-scope items
  // (no per-tooth visualization; offered only in the plan UI).
  odontogram_treatment_type: ClinicalType | null
  visualization_rules: VisualizationRuleLayer[]
  visualization_config: Record<string, unknown>
  clinical_category: string | null
  // Category info
  category_key: string
  category_names: Record<string, string>
}

// ============================================================================
// Budget Types (Simplified)
// ============================================================================

export type BudgetStatus
  = | 'draft' // Initial state, editable
    | 'sent' // Sent to patient, awaiting response
    | 'accepted' // Patient accepted, ready for treatment/invoicing
    | 'completed' // All work done
    | 'rejected' // Patient rejected (terminal)
    | 'expired' // Validity period passed (terminal)
    | 'cancelled' // Cancelled before acceptance (terminal)

export type DiscountType = 'percentage' | 'absolute'

export type SignatureType = 'full_acceptance' | 'rejection'

export type SignatureMethod = 'click_accept' | 'drawn' | 'external_provider'

export type RelationshipToPatient = 'patient' | 'guardian' | 'representative'

// Brief types for nested responses
export interface PatientBrief {
  id: string
  first_name: string
  last_name: string
  phone?: string
  email?: string
}

export interface UserBrief {
  id: string
  first_name: string
  last_name: string
}

export interface CatalogItemBrief {
  id: string
  internal_code: string
  names: Record<string, string>
  default_price?: number
}

// Budget Item
export interface BudgetItem {
  id: string
  budget_id: string
  catalog_item_id: string
  // Pricing
  unit_price: number
  quantity: number
  // Line discount
  discount_type?: DiscountType
  discount_value?: number
  // VAT
  vat_type_id?: string
  vat_rate: number
  // Calculated totals
  line_subtotal: number
  line_discount: number
  line_tax: number
  line_total: number
  /** Ex-tax share of the budget's global discount (populated in budget detail only). */
  global_discount_share: number
  /** VAT-inclusive price after line + global discount (populated in budget detail only). */
  net_line_total: number
  // Dental specifics
  tooth_number?: number
  surfaces?: string[]
  // Odontogram integration
  treatment_id?: string
  // Invoice tracking
  invoiced_quantity: number
  // Display
  display_order: number
  notes?: string
  // Timestamps
  created_at: string
  updated_at: string
  // Related
  catalog_item?: CatalogItemBrief
  vat_type?: VatTypeBrief
}

export interface BudgetItemCreate {
  catalog_item_id: string
  quantity?: number
  unit_price?: number
  discount_type?: DiscountType
  discount_value?: number
  tooth_number?: number
  surfaces?: string[]
  treatment_id?: string
  display_order?: number
  notes?: string
}

export interface BudgetItemUpdate {
  quantity?: number
  unit_price?: number
  discount_type?: DiscountType
  discount_value?: number
  tooth_number?: number
  surfaces?: string[]
  display_order?: number
  notes?: string
}

// Budget Signature
export interface BudgetSignature {
  id: string
  budget_id: string
  signature_type: SignatureType
  signed_items?: string[]
  signed_by_name: string
  signed_by_email?: string
  relationship_to_patient: RelationshipToPatient
  signature_method: SignatureMethod
  signature_data?: Record<string, unknown>
  ip_address?: string
  signed_at: string
  external_signature_id?: string
  external_provider?: string
  document_hash?: string
  created_at: string
}

export interface SignatureCreate {
  signed_by_name: string
  signed_by_email?: string
  relationship_to_patient?: RelationshipToPatient
  signature_data?: Record<string, unknown>
}

// Budget History
export interface BudgetHistoryEntry {
  id: string
  budget_id: string
  action: string
  changed_by: string
  changed_at: string
  previous_state?: Record<string, unknown>
  new_state?: Record<string, unknown>
  notes?: string
  user?: UserBrief
}

// Budget
export interface Budget {
  id: string
  clinic_id: string
  patient_id: string
  // Identification
  budget_number: string
  version: number
  parent_budget_id?: string
  // Status
  status: BudgetStatus
  // Validity
  valid_from: string
  valid_until?: string
  // Assignments
  created_by: string
  assigned_professional_id?: string
  // Global discount
  global_discount_type?: DiscountType
  global_discount_value?: number
  // Totals
  subtotal: number
  total_discount: number
  total_tax: number
  total: number
  // Notes
  internal_notes?: string
  patient_notes?: string
  // Insurance
  insurance_estimate?: number
  // Public link token (ADR 0006). Present on every budget; reception
  // shares ``${origin}/p/budget/${public_token}`` with the patient.
  public_token?: string
  // Timestamps
  created_at: string
  updated_at: string
  deleted_at?: string
  // Related
  patient?: PatientBrief
  creator?: UserBrief
  assigned_professional?: UserBrief
}

export interface BudgetDetail extends Budget {
  items: BudgetItem[]
  signatures: BudgetSignature[]
  treatment_plan?: TreatmentPlanBrief
}

export interface BudgetListItem {
  id: string
  budget_number: string
  version: number
  status: BudgetStatus
  valid_from: string
  valid_until?: string
  total: number
  created_at: string
  /** Plan number when generated from a treatment plan (denormalized snapshot). */
  plan_number_snapshot?: string | null
  patient?: PatientBrief
  creator?: UserBrief
}

export interface BudgetCreate {
  patient_id: string
  valid_from?: string
  valid_until?: string
  assigned_professional_id?: string
  global_discount_type?: DiscountType
  global_discount_value?: number
  internal_notes?: string
  patient_notes?: string
  items?: BudgetItemCreate[]
}

export interface BudgetUpdate {
  valid_from?: string
  // null clears the stored value; omitting the key leaves it untouched.
  valid_until?: string | null
  assigned_professional_id?: string | null
  global_discount_type?: DiscountType | null
  global_discount_value?: number | null
  internal_notes?: string | null
  patient_notes?: string | null
}

// Workflow
export type DocumentSendMethod = 'manual' | 'email' | 'whatsapp'

export interface BudgetSendRequest {
  send_email?: boolean
  send_method?: DocumentSendMethod
  custom_message?: string
}

export interface BudgetAcceptRequest {
  signature: SignatureCreate
}

export interface BudgetRejectRequest {
  reason?: string
  signature?: SignatureCreate
}

export interface BudgetCancelRequest {
  reason?: string
}

// Versions
export interface BudgetVersion {
  id: string
  version: number
  status: BudgetStatus
  total: number
  created_at: string
  is_current: boolean
}

export interface BudgetVersionList {
  budget_number: string
  versions: BudgetVersion[]
  current_version: number
}

// ============================================================================
// Notification Types
// ============================================================================

export interface EmailTemplate {
  id: string
  clinic_id?: string
  template_key: string
  locale: string
  subject: string
  body_html: string
  body_text?: string
  variables?: Record<string, unknown>
  description?: string
  is_system: boolean
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface EmailTemplateCreate {
  template_key: string
  locale?: string
  subject: string
  body_html: string
  body_text?: string
  variables?: Record<string, unknown>
  description?: string
  is_active?: boolean
}

export interface EmailTemplateUpdate {
  subject?: string
  body_html?: string
  body_text?: string
  variables?: Record<string, unknown>
  description?: string
  is_active?: boolean
}

export interface NotificationPreference {
  id: string
  clinic_id: string
  patient_id?: string
  user_id?: string
  email_enabled: boolean
  whatsapp_enabled: boolean
  preferences: Record<string, boolean>
  preferred_locale: string
  created_at: string
  updated_at: string
}

export interface NotificationPreferenceUpdate {
  email_enabled?: boolean
  whatsapp_enabled?: boolean
  preferences?: Record<string, boolean>
  preferred_locale?: string
}

export interface NotificationTypeSettings {
  auto_send: boolean
  enabled: boolean
  hours_before?: number
  recall_mode?: 'created' | 'before_due'
  days_before?: number
  reminder_mode?: 'hours' | 'open_days'
  open_days_before?: number
  send_at?: string
  channels?: string[]
}

export type NotificationChannel = 'email' | 'whatsapp' | 'sms'

export interface ClinicNotificationSettings {
  id: string
  clinic_id: string
  /** Channel used for every auto-send. */
  preferred_channel: NotificationChannel
  /** Try the other available channel when the preferred one cannot send. */
  fallback_enabled: boolean
  /** Channels the app renders manual Send buttons for. */
  manual_channels: string[]
  /** Max outbound SMS per clinic per day (sms_gateway budget). */
  sms_daily_limit: number
  /** Allow purely organizational appointment notices without signed consent. */
  care_without_consent: boolean
  /** Computed server-side: channels whose adapter supports this clinic. */
  available_channels: string[]
  open_days_status?: 'available' | 'schedules_unavailable' | 'no_weekly_hours'
  settings: Record<string, NotificationTypeSettings>
  created_at: string
  updated_at: string
}

export interface ClinicNotificationSettingsUpdate {
  preferred_channel?: NotificationChannel
  fallback_enabled?: boolean
  manual_channels?: string[]
  sms_daily_limit?: number
  care_without_consent?: boolean
  settings?: Record<string, Partial<NotificationTypeSettings>>
}

export interface EmailLog {
  id: string
  clinic_id: string
  channel: string
  to_address: string
  patient_id?: string
  template_key: string
  subject?: string
  status: 'queued' | 'sending' | 'sent' | 'failed' | 'skipped' | 'delivered' | 'read'
  attempts: number
  provider?: string
  provider_message_id?: string
  error_message?: string
  created_at: string
  sent_at?: string
  delivered_at?: string
  triggered_by_event?: string
}

export interface ManualSendRequest {
  notification_type: string
  patient_id?: string
  appointment_id?: string
  budget_id?: string
  /** Explicit channel for a staff Send button, e.g. `['whatsapp']`. */
  channels?: NotificationChannel[]
  custom_context?: Record<string, unknown>
}

export interface ManualSendResponse {
  success: boolean
  message: string
  log_id?: string
}

export interface TestEmailRequest {
  to_email: string
}

export interface TestEmailResponse {
  success: boolean
  message: string
  provider: string
}

// SMTP Settings types
export type SmtpProvider = 'smtp' | 'console' | 'disabled'

export interface SmtpSettings {
  provider: SmtpProvider
  host: string | null
  port: number | null
  username: string | null
  has_password: boolean
  use_tls: boolean
  use_ssl: boolean
  from_email: string | null
  from_name: string | null
  is_active: boolean
  is_verified: boolean
  last_verified_at: string | null
}

export interface SmtpSettingsUpdate {
  provider?: SmtpProvider
  host?: string
  port?: number
  username?: string
  password?: string
  use_tls?: boolean
  use_ssl?: boolean
  from_email?: string
  from_name?: string
}

export interface SmtpTestRequest {
  host: string
  port: number
  username?: string
  password?: string
  use_tls: boolean
  use_ssl: boolean
  from_email: string
  to_email: string
}

// ============================================================================
// Billing Types
// ============================================================================

export type InvoiceStatus = 'draft' | 'issued' | 'partial' | 'paid' | 'cancelled' | 'voided'

export type PaymentMethod
  = | 'cash' | 'card' | 'bank_transfer' | 'direct_debit' | 'insurance'
  // India (#365 / #263) — shown only to clinics with country IN.
    | 'upi' | 'netbanking'
    | 'other'

// ============================================================================
// Payments module (issue #53). Patient-centric Payment, allocations,
// refunds, ledger, reports. See ADR 0010.
// ============================================================================

export type AllocationTarget = 'budget' | 'on_account'
export type RefundReason = 'duplicate' | 'overpaid' | 'treatment_cancelled' | 'dispute' | 'other'

export interface PaymentAllocation {
  id: string
  target_type: AllocationTarget
  target_id?: string
  amount: number
  created_at: string
  created_by: string
  method?: PaymentMethod
  /** Share of the payment's refunds; set by the budget allocations endpoint only (#1030). */
  refunded?: number | null
}

export interface PaymentAllocationCreate {
  target_type: AllocationTarget
  target_id?: string
  amount: number
}

export interface PaymentRefund {
  id: string
  payment_id: string
  amount: number
  method: PaymentMethod
  reason_code: RefundReason
  reason_note?: string
  refunded_at: string
  refunded_by: string
  refunder?: UserBrief
}

export interface PaymentRefundCreate {
  amount: number
  method: PaymentMethod
  reason_code: RefundReason
  reason_note?: string
}

export interface PaymentRecord {
  id: string
  clinic_id: string
  patient_id: string
  amount: number
  currency: string
  method: PaymentMethod
  payment_date: string
  reference?: string
  notes?: string
  recorded_by: string
  created_at: string
  updated_at: string
  allocations: PaymentAllocation[]
  refunded_total: number
  net_amount: number
  recorder?: UserBrief
  patient?: { id: string, first_name: string, last_name: string }
}

export interface PaymentRecordCreate {
  patient_id: string
  amount: number
  method: PaymentMethod
  payment_date?: string
  reference?: string
  notes?: string
  allocations: PaymentAllocationCreate[]
}

export interface PaymentReallocate {
  allocations: PaymentAllocationCreate[]
}

export interface PatientLedgerEntry {
  entry_type: 'payment' | 'refund' | 'earned'
  occurred_at: string
  amount: number
  reference_id: string
  description?: string
  // Earned-only enrichment populated by the timeline builder when
  // the entry resolves to a Treatment row.
  treatment_id?: string | null
  treatment_name?: string | null
  treatment_status?: string | null
  professional_id?: string | null
  professional_name?: string | null
}

export interface PatientLedger {
  patient_id: string
  currency: string
  total_paid: number
  total_earned: number
  patient_credit: number
  clinic_receivable: number
  on_account_balance: number
  timeline: PatientLedgerEntry[]
}

export interface PaymentsSummary {
  period_start: string
  period_end: string
  currency: string
  total_collected: number
  total_refunded: number
  net_collected: number
  patient_credit_total: number
  clinic_receivable_total: number
  refund_ratio: number
  payment_count: number
  refund_count: number
}

export interface MethodBreakdown {
  method: string
  total: number
  count: number
}

export interface ProfessionalBreakdown {
  professional_id?: string
  professional_name?: string
  total_earned: number
  count: number
}

export interface AgingBucket {
  label: string
  total: number
  patient_count: number
}

export interface AgingBuckets {
  currency: string
  buckets: AgingBucket[]
}

export interface RefundsReport {
  period_start: string
  period_end: string
  currency: string
  total_refunded: number
  refund_ratio: number
  by_reason: { reason_code: string, total: number, count: number }[]
  by_method: MethodBreakdown[]
}

export interface PaymentsTrendPoint {
  bucket_start: string
  collected: number
  refunded: number
  net: number
}

export interface PaymentsTrends {
  granularity: 'day' | 'week' | 'month' | 'year'
  currency: string
  points: PaymentsTrendPoint[]
}

// Billing-side link to a Payment (issue #53).
/**
 * Patient summary embedded in invoice responses (billing's own
 * `PatientBrief`): unlike the shared brief it carries the billing party
 * fields, because drafts take billing data from the patient dynamically.
 */
export interface InvoicePatientBrief extends PatientBrief {
  billing_name?: string | null
  billing_tax_id?: string | null
  billing_address?: PatientBillingAddress | null
  billing_email?: string | null
  has_complete_billing_info: boolean
}

export interface InvoicePayment {
  id: string
  invoice_id: string
  payment_id: string
  amount: number
  /** What the link brought to the invoice, net of refunds made before it (#1030). */
  imputed_amount?: number | null
  created_by: string
  created_at: string
}

/** Invoice↔payment link row with the payment embedded (GET /invoices/{id}/payments). */
export interface InvoicePaymentDetail extends InvoicePayment {
  payment: PaymentRecord
}

export interface InvoicePaymentApply {
  amount: number
  method: PaymentMethod
  payment_date?: string
  reference?: string
  notes?: string
}

export interface OnAccountPaymentCandidate {
  id: string
  payment_date: string
  method: PaymentMethod
  amount: number
  available: number
  reference?: string | null
  notes?: string | null
  source_type?: 'on_account' | 'budget'
  budget_id?: string | null
  budget_number?: string | null
  budget_status?: string | null
  can_link_invoice?: boolean
  line_match_warning?: boolean
  unmatched_line_count?: number
}

export interface BudgetPaymentAction {
  payment_id: string
  mode: 'link_invoice' | 'reallocate'
}

export interface ApplyOnAccountRequest {
  payment_id?: string
  payment_ids?: string[]
  amount?: number
  budget_actions?: BudgetPaymentAction[]
}

export interface ApplyOnAccountResponse {
  links: InvoicePayment[]
  invoice_status: InvoiceStatus
  total_paid: number
  balance_due: number
  applied_amount: number
  linked_budget_id?: string | null
  unmatched_line_count?: number
  warnings?: string[]
}

export interface MatchingBudgetItemProbe {
  catalog_item_id?: string | null
  quantity: number
  unit_price: number
}

export interface MatchingBudgetLineMatch {
  item_index: number
  budget_item_id?: string | null
  exact_price_match: boolean
  is_installment_match: boolean
}

export interface MatchingBudgetCandidate {
  budget_id: string
  budget_number: string
  status: string
  total: number
  matches: MatchingBudgetLineMatch[]
  has_installment_match: boolean
  unmatched_count: number
}

export type SeriesType = 'invoice' | 'credit_note'

// Invoice Series
export interface InvoiceSeries {
  id: string
  clinic_id: string
  prefix: string
  series_type: SeriesType
  description?: string
  current_number: number
  reset_yearly: boolean
  last_reset_year?: number
  is_default: boolean
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface InvoiceSeriesCreate {
  prefix: string
  series_type: SeriesType
  description?: string
  reset_yearly?: boolean
  is_default?: boolean
}

export interface InvoiceSeriesUpdate {
  prefix?: string
  description?: string | null
  reset_yearly?: boolean
  is_default?: boolean
  is_active?: boolean
}

export interface SeriesResetRequest {
  new_number: number
}

// Invoice Item
export interface InvoiceItem {
  id: string
  invoice_id: string
  budget_item_id?: string
  catalog_item_id?: string
  // Description
  description: string
  internal_code?: string
  // Pricing
  unit_price: number
  quantity: number
  // Discounts
  discount_type?: DiscountType
  discount_value?: number
  // VAT
  vat_type_id?: string
  vat_rate: number
  vat_exempt_reason?: string
  // Calculated totals
  line_subtotal: number
  line_discount: number
  line_tax: number
  line_total: number
  // Dental context
  tooth_number?: number
  surfaces?: string[]
  // Display
  display_order: number
  // Timestamps
  created_at: string
  updated_at: string
  // Related
  catalog_item?: CatalogItemBrief
  vat_type?: VatTypeBrief
}

export interface InvoiceItemCreate {
  description: string
  internal_code?: string
  catalog_item_id?: string
  unit_price: number
  quantity?: number
  discount_type?: DiscountType
  discount_value?: number
  vat_type_id?: string
  vat_exempt_reason?: string
  tooth_number?: number
  surfaces?: string[]
  display_order?: number
  budget_item_id?: string
}

export interface InvoiceItemFromBudget {
  budget_item_id: string
  quantity?: number
}

export interface InvoiceItemUpdate {
  description?: string
  catalog_item_id?: string | null
  unit_price?: number
  quantity?: number
  tooth_number?: number | null
  surfaces?: string[] | null
  discount_type?: DiscountType | null
  discount_value?: number | null
  vat_type_id?: string
  vat_exempt_reason?: string
  display_order?: number
}

// Invoice History
export interface InvoiceHistoryEntry {
  id: string
  invoice_id: string
  action: string
  changed_by: string
  changed_at: string
  previous_state?: Record<string, unknown>
  new_state?: Record<string, unknown>
  notes?: string
  user?: UserBrief
}

// Invoice Brief (for references)
export interface InvoiceBrief {
  id: string
  invoice_number: string
  status: InvoiceStatus
  total: number
  issue_date?: string
}

// Billing Address
export interface BillingAddress {
  street?: string
  city?: string
  postal_code?: string
  province?: string
  country?: string
}

// Invoice
export interface Invoice {
  id: string
  clinic_id: string
  patient_id: string
  // Identification (null for drafts, assigned when issued)
  invoice_number: string | null
  sequential_number: number | null
  series_id: string | null
  // Links
  budget_id?: string
  credit_note_for_id?: string
  // Status
  status: InvoiceStatus
  is_historical: boolean
  // Dates
  issue_date?: string
  due_date?: string
  payment_term_days: number
  // Billing data
  billing_name: string
  billing_tax_id?: string
  billing_address?: BillingAddress
  billing_email?: string
  // Totals
  subtotal: number
  total_discount: number
  total_tax: number
  total: number
  total_paid: number
  balance_due: number
  credited_total?: number
  is_fully_credited?: boolean
  // Notes
  internal_notes?: string
  public_notes?: string
  // Extensibility
  compliance_data?: Record<string, unknown>
  document_hash?: string
  // Audit
  created_by: string
  issued_by?: string
  // Timestamps
  created_at: string
  updated_at: string
  deleted_at?: string
  // Related
  patient?: InvoicePatientBrief
  creator?: UserBrief
  issuer?: UserBrief
  budget?: BudgetBrief
  credit_note_for?: InvoiceBrief
}

export interface InvoiceDetail extends Invoice {
  recipient_tax_id_required: boolean
  items: InvoiceItem[]
  invoice_payments: InvoicePayment[]
  /** Plan behind the linked quote, resolved at read time. */
  treatment_plan?: { id: string, plan_number: string, title?: string | null, status: string } | null
}

export interface InvoiceListItem {
  id: string
  invoice_number: string | null // Null for drafts (assigned when issued)
  status: InvoiceStatus
  is_historical: boolean
  credit_note_for_id?: string | null
  issue_date?: string
  due_date?: string
  total: number
  total_paid: number
  balance_due: number
  credited_total?: number
  is_fully_credited?: boolean
  created_at: string
  // Generic compliance summary keyed by ISO country (e.g.
  // {"ES": {state, severity, error_message, ...}}). Owned by the
  // active compliance module — billing exposes it raw.
  compliance_data?: Record<string, Record<string, unknown>> | null
  patient?: InvoicePatientBrief
  creator?: UserBrief
}

export interface BudgetBrief {
  id: string
  budget_number: string
  status: BudgetStatus
  total: number
}

export interface InvoiceCreate {
  patient_id: string
  series_id?: string
  // Billing data removed - drafts get it from patient dynamically
  payment_term_days?: number
  due_date?: string
  internal_notes?: string
  public_notes?: string
  budget_id?: string
  items?: InvoiceItemCreate[]
}

export interface InvoiceFromBudgetCreate {
  items: InvoiceItemFromBudget[]
  // Billing data removed - drafts get it from patient dynamically
  payment_term_days?: number
  due_date?: string
  internal_notes?: string
  public_notes?: string
}

export interface InvoiceUpdate {
  patient_id?: string // Can change patient for draft invoices (without budget)
  // Billing data removed - drafts get it from patient dynamically
  payment_term_days?: number
  // null clears the field
  due_date?: string | null
  internal_notes?: string | null
  public_notes?: string | null
}

// Workflow
export interface InvoiceIssueRequest {
  issue_date?: string
  apply_on_account?: boolean
  on_account_amount?: string
}

export interface InvoiceSendRequest {
  send_email: boolean
  send_method?: DocumentSendMethod
  custom_message?: string
}

export interface CreditNoteItemSelect {
  invoice_item_id: string
  quantity?: number
}

export interface CreditNoteCreate {
  reason: string
  items?: CreditNoteItemSelect[]
  internal_notes?: string
  public_notes?: string
}

// Report Types
export interface VatSummaryItem {
  vat_type_id?: string
  vat_rate: number
  vat_name: string
  base_amount: number
  tax_amount: number
  total_amount: number
}

export interface BillingSummary {
  period_start: string
  period_end: string
  total_invoiced: number
  total_paid: number
  total_pending: number
  invoice_count: number
  paid_count: number
  overdue_count: number
  vat_breakdown: VatSummaryItem[]
}

export interface OverdueInvoice {
  id: string
  invoice_number: string
  patient_name: string
  issue_date: string
  due_date: string
  days_overdue: number
  balance_due: number
}

/** ``GET /reports/billing/overdue``: rows capped at ``limit``, totals uncapped (#1501). */
export interface OverdueInvoiceList {
  data: OverdueInvoice[]
  total: number
  total_balance_due: number
}

export interface PaymentMethodSummary {
  payment_method: string
  total_amount: number
  payment_count: number
}

export interface ProfessionalBillingSummary {
  professional_id: string
  professional_name: string
  total_invoiced: number
  invoice_count: number
}

export interface NumberingGap {
  series_prefix: string
  year: number
  missing_numbers: number[]
}

export interface PatientBillingSummary {
  patient_id: string
  // Budget metrics
  total_budgeted: number
  total_discount: number
  work_in_progress: number
  work_completed: number
  // Invoice metrics
  total_invoiced: number
  total_paid: number
  balance_pending: number
}

// ============================================================================
// Patient Extended Types (Medical History, Emergency Contact, Timeline)
// ============================================================================

// Patient Address
export interface PatientAddress {
  street?: string
  city?: string
  postal_code?: string
  province?: string
  country?: string
}

// Emergency Contact
export interface EmergencyContact {
  name: string
  relationship?: string
  phone: string
  email?: string
  is_legal_guardian: boolean
}

// Legal Guardian (for minors)
export interface LegalGuardian {
  name: string
  relationship: string // parent, grandparent, legal_tutor, other
  dni?: string
  phone: string
  email?: string
  address?: string
  notes?: string
}

// Medical History Entry Types
// `reference_id` is a loose link to an item in the optional
// medical_reference module's lookup lists (no FK). It stays undefined
// for free-text entries created without that module installed.
export interface AllergyEntry {
  name: string
  type?: string // drug, food, material, environmental
  severity: 'low' | 'medium' | 'high' | 'critical'
  reaction?: string
  notes?: string
  reference_id?: string | null
}

export interface MedicationEntry {
  name: string
  dosage?: string
  frequency?: string
  start_date?: string
  notes?: string
  reference_id?: string | null
}

export interface SystemicDiseaseEntry {
  name: string
  type?: string // cardiovascular, respiratory, endocrine, etc.
  diagnosis_date?: string
  is_controlled: boolean
  is_critical: boolean
  medications?: string
  notes?: string
  reference_id?: string | null
}

export interface SurgicalHistoryEntry {
  procedure: string
  surgery_date?: string
  complications?: string
  notes?: string
  reference_id?: string | null
}

// Full Medical History
export interface MedicalHistory {
  // Lists
  allergies: AllergyEntry[]
  medications: MedicationEntry[]
  systemic_diseases: SystemicDiseaseEntry[]
  surgical_history: SurgicalHistoryEntry[]

  // Special conditions
  is_pregnant: boolean
  pregnancy_week?: number
  is_lactating: boolean

  // Anticoagulants
  is_on_anticoagulants: boolean
  anticoagulant_medication?: string
  inr_value?: number
  last_inr_date?: string

  // Lifestyle
  is_smoker: boolean
  smoking_frequency?: string
  alcohol_consumption?: string

  // Dental specific
  bruxism: boolean

  // Anesthesia
  adverse_reactions_to_anesthesia: boolean
  anesthesia_reaction_details?: string

  // Metadata
  version?: string
  last_updated_at?: string
  last_updated_by?: string
}

// Patient Alert
export interface PatientAlert {
  type: 'allergy' | 'pregnancy' | 'lactating' | 'anticoagulant' | 'anesthesia_reaction' | 'systemic_disease'
  severity: 'low' | 'medium' | 'high' | 'critical'
  /** Spanish fallback label from the API; render ``alertTitle()`` instead. */
  title: string
  details?: string
  /** Raw values behind the label (name, week, medication, inr), by type. */
  params?: Record<string, string | number | null>
}

// Extended Patient (with all new fields)
export interface PatientExtended extends Patient {
  // Extended demographics
  gender?: 'male' | 'female' | 'other' | 'prefer_not_say'
  national_id?: string
  national_id_type?: 'dni' | 'nie' | 'passport'
  profession?: string
  workplace?: string
  preferred_language: string
  address?: PatientAddress
  photo_url?: string

  // Emergency contact
  emergency_contact?: EmergencyContact

  // Legal guardian (for minors)
  legal_guardian?: LegalGuardian

  // Computed alerts
  active_alerts: PatientAlert[]
}

export interface PatientExtendedUpdate extends PatientUpdate {
  // Extended demographics (`null` clears, see PatientUpdate)
  gender?: string | null
  national_id?: string | null
  national_id_type?: string | null
  profession?: string | null
  workplace?: string | null
  preferred_language?: string
  address?: PatientAddress | null
  photo_url?: string | null

  // Emergency contact
  emergency_contact?: EmergencyContact

  // Legal guardian (for minors)
  legal_guardian?: LegalGuardian
}

// Timeline Types
export type TimelineCategory = 'visit' | 'treatment' | 'financial' | 'communication' | 'medical' | 'document' | 'note'

export interface TimelineEntry {
  id: string
  event_type: string
  event_category: TimelineCategory
  source_table: string
  source_id: string
  title: string
  description?: string
  event_data?: Record<string, unknown>
  occurred_at: string
  created_by?: string
}

export interface TimelineResponse {
  entries: TimelineEntry[]
  total: number
  page: number
  page_size: number
  has_more: boolean
}

// ============================================================================
// Document Types (Media Module)
// ============================================================================

export type DocumentType = 'consent' | 'id_scan' | 'insurance' | 'report' | 'referral' | 'other'

export type MediaKind = 'document' | 'photo' | 'xray' | 'scan' | 'video'
export type MediaCategory = 'intraoral' | 'extraoral' | 'xray' | 'clinical' | 'other'

export interface UploaderBrief {
  id: string
  first_name: string
  last_name: string
}

export interface Document {
  id: string
  patient_id: string
  document_type: DocumentType
  title: string
  description?: string
  original_filename: string
  mime_type: string
  file_size: number
  status: 'active' | 'archived'
  // Media taxonomy (issue #55)
  media_kind: MediaKind
  media_category?: MediaCategory | null
  media_subtype?: string | null
  captured_at?: string | null
  paired_document_id?: string | null
  tags: string[]
  uploaded_by: string
  uploader?: UploaderBrief
  created_at: string
  updated_at: string
  // Convenience download URLs (server-decorated). thumb/medium are null for
  // non-thumbnailable documents (PDFs, etc.); full is always present.
  thumb_url?: string | null
  medium_url?: string | null
  full_url?: string | null
}

export interface DocumentBrief {
  id: string
  document_type: string
  title: string
  original_filename: string
  mime_type: string
  file_size: number
  media_kind: MediaKind
  media_category?: MediaCategory | null
  media_subtype?: string | null
  created_at: string
}

export interface DocumentCreate {
  document_type: DocumentType
  title: string
  description?: string
}

export interface DocumentUpdate {
  document_type?: DocumentType
  title?: string
  description?: string
}

export interface PhotoMetadataUpdate {
  media_category?: MediaCategory | null
  media_subtype?: string | null
  captured_at?: string | null
  tags?: string[] | null
  paired_document_id?: string | null
}

export interface MediaAttachment {
  id: string
  document_id: string
  owner_type: string
  owner_id: string
  display_order: number
  created_at: string
  document?: DocumentBrief | null
  thumb_url?: string | null
}

export interface AttachmentCreate {
  document_id: string
  owner_type: string
  owner_id: string
  display_order?: number
}

// ============================================================================
// Treatment Plan Types
// ============================================================================

export type TreatmentPlanStatus = 'draft' | 'pending' | 'active' | 'completed' | 'closed' | 'archived'

export type PlannedItemStatus = 'pending' | 'completed' | 'cancelled'

/** Nested Treatment brief embedded in plan items (subset of Treatment). */
export interface TreatmentBrief {
  id: string
  clinical_type: ClinicalType
  scope: 'tooth' | 'multi_tooth' | 'global_mouth' | 'global_arch'
  arch?: 'upper' | 'lower' | null
  status: TreatmentStatus
  catalog_item_id?: string | null
  catalog_item?: TreatmentCatalogItemBrief | null
  price_snapshot?: string | null
  notes?: string | null
  /** Set when the treatment was deleted from the odontogram. */
  deleted_at?: string | null
  teeth: Array<{
    tooth_number: number
    role?: 'pillar' | 'pontic' | null
    surfaces?: Surface[] | null
  }>
}

// Brief treatment plan info (for embedding in items)
export interface TreatmentPlanBrief {
  id: string
  plan_number: string
  title?: string
  status: TreatmentPlanStatus
}

// Planned Treatment Item (references a single Treatment via treatment_id).
export type PlanItemSessionStatus = 'pending' | 'completed' | 'cancelled'

export interface PlanItemSession {
  id: string
  sequence: number
  label?: string | null
  amount: number | string
  status: PlanItemSessionStatus
  completed_at?: string | null
  completed_by?: string | null
  notes?: string | null
}

export interface PlannedTreatmentItem {
  id: string
  clinic_id: string
  treatment_plan_id: string
  treatment_id: string
  sequence_order: number
  status: PlannedItemStatus
  completed_without_appointment: boolean
  completed_at?: string
  completed_by?: string
  assigned_professional_id?: string | null
  notes?: string
  created_at: string
  updated_at: string
  // Nested data
  treatment?: TreatmentBrief
  catalog_item?: TreatmentCatalogItemBrief
  sessions?: PlanItemSession[]
  // Optional plan info (enriched client-side for appointment selector)
  treatment_plan?: TreatmentPlanBrief
}

export interface PlannedTreatmentItemCreate {
  treatment_id: string
  sequence_order?: number
  notes?: string
  assigned_professional_id?: string | null
  installments?: number | null
  installment_labels?: string[]
  /** Agreed price of each instalment; needs `installments` and the price-override permission. */
  installment_unit_price?: string | null
}

export interface UpdateItemInstallmentsRequest {
  installments: number
  installment_labels?: string[]
}

export interface PlannedTreatmentItemUpdate {
  sequence_order?: number
  notes?: string
  assigned_professional_id?: string | null
}

export interface CompleteItemRequest {
  completed_without_appointment?: boolean
  notes?: string
  /** Active professional who did the work; omitted = server default. */
  performed_by?: string
}

// Clinical notes — owned by the ``clinical_notes`` module since issue #60.
// Polymorphic over four note_type / owner_type pairings:
//   administrative + diagnosis → owner_type='patient'
//   treatment                  → owner_type='treatment' (odontogram.Treatment.id)
//   treatment_plan             → owner_type='plan' (treatment_plans.id)
export type NoteType
  = | 'administrative'
    | 'diagnosis'
    | 'treatment'
    | 'treatment_plan'
    | 'appointment_clinical'
    | 'appointment_administrative'

export type ClinicalNoteOwnerType = 'patient' | 'treatment' | 'plan' | 'appointment'
export type AttachmentOwnerType = ClinicalNoteOwnerType | 'clinical_note'

export interface NoteAttachment {
  id: string
  document_id: string
  owner_type: AttachmentOwnerType
  owner_id: string
  display_order: number
  created_at: string
  // Document brief — populated by clinical_notes router for inline rendering
  // (preview thumbnail, click-to-lightbox). All optional so transitional
  // callers that don't decorate still parse.
  title?: string | null
  mime_type?: string | null
  media_kind?: MediaKind | null
  thumb_url?: string | null
  medium_url?: string | null
  full_url?: string | null
}

export interface ClinicalNote {
  id: string
  clinic_id: string
  note_type: NoteType
  owner_type: ClinicalNoteOwnerType
  owner_id: string
  tooth_number: number | null
  body: string
  author_id: string
  author?: ClinicalNoteAuthor | null
  created_at: string
  updated_at: string
  attachments: NoteAttachment[]
}

export interface ClinicalNoteCreate {
  note_type: NoteType
  owner_type: ClinicalNoteOwnerType
  owner_id: string
  tooth_number?: number | null
  body: string
  attachment_document_ids?: string[]
}

export interface ClinicalNoteUpdate {
  body: string
  /** Append-only: linked to the note on top of its current attachments. */
  attachment_document_ids?: string[]
}

export interface NoteAttachmentCreate {
  owner_type: AttachmentOwnerType
  owner_id: string
  document_id: string
  note_id?: string | null
  display_order?: number
}

export interface ClinicalNoteAuthor {
  id: string
  full_name: string | null
  email: string | null
}

export interface ClinicalNoteLinked {
  kind: 'patient' | 'treatment' | 'plan' | 'appointment'
  id: string | null
  label: string | null
  tooth_number: number | null
  /** The owning treatment or plan was removed; its notes stay attached (#1401). */
  removed?: boolean
}

export interface RecentNoteEntry {
  id: string
  note_type: NoteType
  owner_type: ClinicalNoteOwnerType
  owner_id: string
  tooth_number: number | null
  body: string
  created_at: string
  updated_at: string
  author: ClinicalNoteAuthor
  linked: ClinicalNoteLinked
  attachments: NoteAttachment[]
}

export interface ClinicalNoteEntry {
  source: 'plan' | 'treatment' | 'visit'
  note_id: string | null
  owner_id: string
  plan_item_id: string | null
  body: string
  author_id: string | null
  author: ClinicalNoteAuthor | null
  created_at: string
  updated_at: string | null
  attachments: NoteAttachment[]
}

export interface PlanItemSummary {
  id: string
  treatment_id: string
  sequence_order: number
  status: string
  label: string | null
  teeth: number[]
}

export interface PlanItemNotesGroup {
  plan_item: PlanItemSummary
  notes: ClinicalNoteEntry[]
}

export interface PlanSummary {
  id: string
  plan_number: string
  title: string | null
  status: string
  created_at: string
}

export interface PlanNotesGroup {
  plan: PlanSummary
  plan_notes: ClinicalNoteEntry[]
  treatments: PlanItemNotesGroup[]
}

export interface NoteTemplate {
  id: string
  category: string
  i18n_key: string
  body_i18n_key: string
  body: string
}

export interface AppointmentTreatmentNoteUpdate {
  notes?: string | null
  completed_in_appointment?: boolean | null
}

export interface AppointmentTreatmentNoteResponse {
  id: string
  appointment_id: string
  planned_treatment_item_id: string | null
  catalog_item_id: string | null
  display_order: number
  completed_in_appointment: boolean
  notes: string | null
  created_at: string | null
}

// Treatment Plan
export interface TreatmentPlan {
  id: string
  clinic_id: string
  patient_id: string
  plan_number: string
  title?: string
  status: TreatmentPlanStatus
  budget_id?: string
  assigned_professional_id?: string
  created_by: string
  created_at: string
  updated_at: string
  item_count: number
  completed_count: number
  cancelled_count: number
  total: number
  // Set while status === 'closed' (see treatment_plan/models.py).
  closure_reason?: string | null
  closure_note?: string | null
  closed_at?: string | null
  patient?: PatientBrief
  budget?: BudgetBrief
}

export interface TreatmentPlanDetail extends TreatmentPlan {
  diagnosis_notes?: string
  internal_notes?: string
  items: PlannedTreatmentItem[]
  patient?: PatientBrief
  budget?: BudgetBrief
}

export interface TreatmentPlanCreate {
  patient_id: string
  title?: string
  assigned_professional_id?: string
  diagnosis_notes?: string
  internal_notes?: string
}

export interface TreatmentPlanUpdate {
  title?: string
  assigned_professional_id?: string
  diagnosis_notes?: string
  internal_notes?: string
  /**
   * When true and the plan's `assigned_professional_id` changes, the backend
   * reassigns pending items still pointing at the previous plan doctor.
   * Items with an explicit override or completed items are left alone.
   */
  reassign_pending_items?: boolean
}

export interface TreatmentPlanStatusUpdate {
  status: TreatmentPlanStatus
}

// Budget integration
export interface LinkBudgetRequest {
  budget_id: string
}

export interface GenerateBudgetResponse {
  budget_id: string
  budget_number: string
}

export type CodeLang = typeof SUPPORTED_LOCALES[number]
