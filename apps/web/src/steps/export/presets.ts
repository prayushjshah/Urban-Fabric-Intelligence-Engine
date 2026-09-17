import type { ExportFormat } from '@/api';

/** The three export presets shown by default (ui-disclosure.md, Step 5). */
export const PRESETS = [
  {
    id: 'rhino',
    title: 'For Rhino',
    detail: '3D model (3DM) and guideline book (PDF)',
    formats: ['3dm', 'pdf_book'],
  },
  {
    id: 'bim',
    title: 'For Revit / BIM',
    detail: 'Building model (IFC) and guideline book (PDF)',
    formats: ['ifc', 'pdf_book'],
  },
  {
    id: 'gis',
    title: 'For GIS',
    detail: 'Map layers (GeoJSON) and area schedule (XLSX)',
    formats: ['geojson', 'xlsx'],
  },
] as const satisfies readonly {
  id: string;
  title: string;
  detail: string;
  formats: readonly ExportFormat[];
}[];

export type PresetId = (typeof PRESETS)[number]['id'];
