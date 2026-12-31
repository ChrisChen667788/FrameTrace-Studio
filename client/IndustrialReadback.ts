// Nominal dimensions come from STEP re-reading. Do not feed them to the
// inspection endpoint as observed measurements.
export type CylinderReading = {
  feature: string;
  centre_mm: [number, number];
  diameter_mm: number;
};

export function offset(base: CylinderReading, target: CylinderReading) {
  const dx = target.centre_mm[0] - base.centre_mm[0];
  const dy = target.centre_mm[1] - base.centre_mm[1];
  return { dx, dy, distance: Math.hypot(dx, dy) };
}

export const nominal = (value: number) => Number(value.toFixed(6)).toString();

export function nominalOffsetsCsv(
  project: string,
  revision: number,
  base: CylinderReading,
  holes: CylinderReading[],
) {
  // Only stable IDs go into spreadsheets. Omit titles, notes and file paths.
  const id = (value: string) =>
    /^[a-z0-9][a-z0-9_-]*$/i.test(value) ? value : "unknown";
  const rows = [
    "project_id,revision,source,datum_feature,target_feature,delta_x_mm,delta_y_mm,centre_distance_mm",
  ];
  for (const target of holes) {
    if (target.feature === base.feature || target.feature === "shell") continue;
    const { dx, dy, distance } = offset(base, target);
    rows.push(
      [
        id(project),
        revision,
        "STEP_nominal",
        id(base.feature),
        id(target.feature),
        nominal(dx),
        nominal(dy),
        nominal(distance),
      ].join(","),
    );
  }
  return rows.join("\r\n") + "\r\n";
}
