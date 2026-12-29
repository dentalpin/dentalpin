/**
 * Centralized permission configuration.
 *
 * All permission checks should reference this config instead of
 * hardcoding permission strings throughout the codebase.
 */

// Resource-action permission mapping
export const PERMISSIONS = {
  patients: {
    read: 'patients.read',
    write: 'patients.write'
  },
  medicalHistory: {
    read: 'patients_clinical.medical.read',
    write: 'patients_clinical.medical.write'
  },
  patientIntake: {
    configure: 'patient_intake.configure',
    issue: 'patient_intake.issue',
    reviewAdmin: 'patient_intake.review_admin',
    reviewClinical: 'patient_intake.review_clinical',
    withdraw: 'patient_intake.withdraw'
  },
  emergencyContact: {
    read: 'patients_clinical.emergency.read',
    write: 'patients_clinical.emergency.write'
  },
  appointments: {
    read: 'agenda.appointments.read',
    write: 'agenda.appointments.write'
  },
  cabinets: {
    read: 'agenda.cabinets.read',
    write: 'agenda.cabinets.write'
  },
  users: {
    read: 'admin.users.read',
    write: 'admin.users.write'
  },
  gdpr: {
    auditRead: 'gdpr.audit.read',
    accessLogRead: 'gdpr.access_log.read',
    retentionWrite: 'gdpr.retention.write'
  },
  odontogram: {
    read: 'odontogram.read',
    write: 'odontogram.write',
    treatmentsRead: 'odontogram.treatments.read',
    treatmentsWrite: 'odontogram.treatments.write',
    treatmentsPriceOverride: 'odontogram.treatments.price_override',
    treatmentsReassignPerformer: 'odontogram.treatments.reassign_performer'
  },
  catalog: {
    read: 'catalog.read',
    write: 'catalog.write',
    admin: 'catalog.admin'
  },
  budget: {
    read: 'budget.read',
    write: 'budget.write',
    admin: 'budget.admin',
    renegotiate: 'budget.renegotiate',
    acceptInClinic: 'budget.accept_in_clinic'
  },
  billing: {
    read: 'billing.read',
    write: 'billing.write',
    admin: 'billing.admin'
  },
  whatsappManual: {
    read: 'whatsapp_manual.read',
    write: 'whatsapp_manual.write',
    settingsWrite: 'whatsapp_manual.settings.write'
  },

  notifications: {
    templatesRead: 'notifications.templates.read',
    templatesWrite: 'notifications.templates.write',
    preferencesRead: 'notifications.preferences.read',
    preferencesWrite: 'notifications.preferences.write',
    logsRead: 'notifications.logs.read',
    logsManage: 'notifications.logs.manage',
    send: 'notifications.send',
    settingsRead: 'notifications.settings.read',
    settingsWrite: 'notifications.settings.write'
  },
  reports: {
    billingRead: 'reports.billing.read',
    budgetsRead: 'reports.budgets.read',
    productionRead: 'reports.production.read',
    productionReassignPerformer: 'reports.production.reassign_performer',
    schedulingRead: 'reports.scheduling.read',
    financialRead: 'reports.financial.read'
  },
  documents: {
    read: 'media.documents.read',
    write: 'media.documents.write'
  },
  attachments: {
    read: 'media.attachments.read',
    write: 'media.attachments.write'
  },
  treatmentPlans: {
    read: 'treatment_plan.plans.read',
    write: 'treatment_plan.plans.write',
    confirm: 'treatment_plan.plans.confirm',
    close: 'treatment_plan.plans.close',
    reactivate: 'treatment_plan.plans.reactivate'
  },
  clinicalNotes: {
    read: 'clinical_notes.notes.read',
    write: 'clinical_notes.notes.write'
  },
  agents: {
    view: 'agents.view',
    supervise: 'agents.supervise',
    configure: 'agents.configure',
    manage: 'agents.manage'
  },
  admin: {
    clinicRead: 'admin.clinic.read',
    clinicWrite: 'admin.clinic.write',
    rolesRead: 'admin.roles.read',
    rolesWrite: 'admin.roles.write'
  },
  migrationImport: {
    jobRead: 'migration_import.job.read',
    jobWrite: 'migration_import.job.write',
    jobExecute: 'migration_import.job.execute',
    binaryWrite: 'migration_import.binary.write'
  },
  payments: {
    recordRead: 'payments.record.read',
    recordWrite: 'payments.record.write',
    recordRefund: 'payments.record.refund',
    reportsRead: 'payments.reports.read'
  },
  payroll: {
    read: 'payroll.read',
    write: 'payroll.write',
    reportsRead: 'payroll.reports.read'
  },
  verifactu: {
    settingsRead: 'verifactu.settings.read',
    settingsConfigure: 'verifactu.settings.configure',
    queueManage: 'verifactu.queue.manage',
    recordsRead: 'verifactu.records.read',
    environmentPromote: 'verifactu.environment.promote'
  },
  indiaGst: {
    settingsRead: 'india_gst.settings.read',
    settingsConfigure: 'india_gst.settings.configure',
    catalogManage: 'india_gst.catalog.manage',
    reportsRead: 'india_gst.reports.read'
  },
  recalls: {
    read: 'recalls.read',
    write: 'recalls.write',
    delete: 'recalls.delete'
  },
  whatsappKapso: {
    settingsRead: 'whatsapp_kapso.settings.read',
    settingsWrite: 'whatsapp_kapso.settings.write'
  },
  razorpay: {
    settingsRead: 'razorpay.settings.read',
    settingsWrite: 'razorpay.settings.write'
  },
  whatsappWebhook: {
    settingsRead: 'whatsapp_webhook.settings.read',
    settingsWrite: 'whatsapp_webhook.settings.write'
  },
  whatsappEvolution: {
    settingsRead: 'whatsapp_evolution.settings.read',
    settingsWrite: 'whatsapp_evolution.settings.write'
  },
  navOnline: {
    settingsRead: 'nav_online.settings.read',
    settingsConfigure: 'nav_online.settings.configure',
    recordsRead: 'nav_online.records.read',
    queueManage: 'nav_online.queue.manage'
  },
  sdiIt: {
    settingsRead: 'sdi_it.settings.read',
    settingsConfigure: 'sdi_it.settings.configure',
    recordsRead: 'sdi_it.records.read',
    recordsManage: 'sdi_it.records.manage'
  },
  sistemaTs: {
    settingsRead: 'sistema_ts.settings.read',
    settingsConfigure: 'sistema_ts.settings.configure',
    documentsRead: 'sistema_ts.documents.read',
    documentsManage: 'sistema_ts.documents.manage',
    oppositionRead: 'sistema_ts.opposition.read',
    oppositionWrite: 'sistema_ts.opposition.write'
  },
  telephony: {
    settingsRead: 'telephony.settings.read',
    settingsWrite: 'telephony.settings.write',
    callsRead: 'telephony.calls.read',
    callsWrite: 'telephony.calls.write'
  },
  schedules: {
    clinicHoursRead: 'schedules.clinic_hours.read',
    clinicHoursWrite: 'schedules.clinic_hours.write',
    professionalRead: 'schedules.professional.read',
    professionalWrite: 'schedules.professional.write',
    professionalOwnRead: 'schedules.professional.own.read',
    professionalOwnWrite: 'schedules.professional.own.write'
  },
  periodontogram: {
    read: 'periodontogram.read',
    write: 'periodontogram.write'
  },
  copilot: {
    chat: 'copilot.chat',
    historyRead: 'copilot.history.read',
    historyReadAll: 'copilot.history.read_all',
    supervise: 'copilot.supervise',
    configure: 'copilot.configure'
  },
  accountingExport: {
    read: 'accounting_export.export.read',
    run: 'accounting_export.export.run'
  },
  labOrders: {
    read: 'lab_orders.read',
    write: 'lab_orders.write'
  },
  patientRelationships: {
    read: 'patient_relationships.read',
    write: 'patient_relationships.write'
  },
  expenses: {
    read: 'expenses.read',
    write: 'expenses.write'
  },
  contacts: {
    read: 'contacts.read',
    write: 'contacts.write'
  },
  staffTasks: {
    read: 'staff_tasks.read',
    write: 'staff_tasks.write'
  },
  inventory: {
    read: 'inventory.read',
    write: 'inventory.write'
  },
  treatmentConsumables: {
    read: 'treatment_consumables.read',
    write: 'treatment_consumables.write'
  },
  activityJournal: {
    read: 'activity_journal.read'
  },
  medicationCatalog: {
    read: 'medication_catalog.read',
    write: 'medication_catalog.write'
  },
  generatedDocuments: {
    read: 'documents.read',
    write: 'documents.write'
  },
  suppliers: {
    read: 'suppliers.read',
    write: 'suppliers.write'
  },
  supplierItems: {
    read: 'supplier_items.read',
    write: 'supplier_items.write'
  },
  purchaseOrders: {
    read: 'purchase_orders.read',
    write: 'purchase_orders.write'
  },
  inventoryReorder: {
    read: 'inventory_reorder.read',
    write: 'inventory_reorder.write'
  },
  supplierRatings: {
    read: 'supplier_ratings.read',
    write: 'supplier_ratings.write'
  },
  prescriptions: {
    read: 'prescriptions.read',
    write: 'prescriptions.write',
    issue: 'prescriptions.issue'
  },
  patientSegments: {
    read: 'patient_segments.read',
    write: 'patient_segments.write'
  },
  leads: {
    read: 'leads.read',
    write: 'leads.write',
    settingsRead: 'leads.settings.read',
    settingsWrite: 'leads.settings.write'
  },
  staffAttendance: {
    read: 'staff_attendance.read',
    write: 'staff_attendance.write'
  },
  treasury: {
    read: 'treasury.read',
    write: 'treasury.write'
  },
  imagingViewer: {
    studies: {
      read: 'imaging_viewer.studies.read',
      write: 'imaging_viewer.studies.write'
    },
    rvg: {
      read: 'imaging_viewer.rvg.read',
      write: 'imaging_viewer.rvg.write'
    }
  },
  imagingAi: {
    jobs: {
      read: 'imaging_ai.jobs.read',
      write: 'imaging_ai.jobs.write'
    }
  },
  orthodontics: {
    casesRead: 'orthodontics.cases.read',
    casesWrite: 'orthodontics.cases.write',
    controlsWrite: 'orthodontics.controls.write',
    settingsManage: 'orthodontics.settings.manage'
  },
  medicalReference: {
    read: 'medical_reference.read',
    write: 'medical_reference.write'
  },
  smsGateway: {
    settingsWrite: 'sms_gateway.settings.write'
  },
  onlineBooking: {
    read: 'online_booking.read',
    write: 'online_booking.write',
    settings: 'online_booking.settings'
  }
} as const

/**
 * Union of every permission string in {@link PERMISSIONS}.
 *
 * Registration sites (`SlotEntry.permission`, settings pages, getting
 * started rules) take this type instead of `string`, so renaming a
 * permission fails at typecheck instead of silently hiding UI (#557).
 */
type DeepPermissionValue<T> = T extends object
  ? { [K in keyof T]: DeepPermissionValue<T[K]> }[keyof T]
  : T

export type PermissionValue = DeepPermissionValue<typeof PERMISSIONS>
