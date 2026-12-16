
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import json

from .reports import (
    calculate_statistics,
    generate_hourly_report,
)
from .report_pdf import render_hourly_pdf


def main():
    print("\n=== HOURLY AI REPORT TEST ===\n")

    # Use the previous completed clock hour in IST.
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime.now(ist)

    window_end = now.replace(
second=0, microsecond=0
    )
    window_start = window_end - timedelta(
        minutes=1)

    # Generate 120 synthetic readings, one every 30 seconds.
    readings = []

    for i in range(2):
        readings.append({
            "measured_at": window_start + timedelta(seconds=i * 30),
            "tds": 280 + (i * 0.08) + (i % 5) * 0.3,
            "turbidity": 1.8 + (i % 10) * 0.04,
            "temperature": 25.5 + (i % 8) * 0.05,
        })

    print("1. Synthetic readings generated:", len(readings))

    # Calculate statistics.
    statistics = calculate_statistics(readings)

    print("\n2. Calculated statistics:")
    print(json.dumps(statistics, indent=2))

    # Call Groq AI.
    print("\n3. Sending readings to Groq AI...")

    assessment, model = generate_hourly_report(
        readings,
        statistics,
        window_start,
        window_end,
    )

    print("\n4. AI analysis completed!")
    print("Model:", model)
    print("\nExecutive Summary:")
    print(assessment.summary)

    print("\nObservations:")
    for item in assessment.observations:
        print("-", item)

    print("\nRecommendations:")
    print(assessment.follow_up)

    # Prepare the report data for PDF generation.
    hourly_report = {
        "window_start": window_start,
        "window_end": window_end,
        "generated_at": datetime.now(ist),
        "sample_count": len(readings),
        "statistics": statistics,
        "report": assessment.model_dump(),
        "model": model,
    }

    # Generate PDF.
    pdf = render_hourly_pdf(hourly_report)

    output_dir = Path("reports")
    output_dir.mkdir(exist_ok=True)

    output_path = output_dir / "test-hourly-report.pdf"
    output_path.write_bytes(pdf)

    print("\n5. PDF generated successfully!")
    print("Location:", output_path.resolve())
    print("PDF size:", len(pdf), "bytes")

    print("\n=== TEST COMPLETED ===")


if __name__ == "__main__":
    main()
