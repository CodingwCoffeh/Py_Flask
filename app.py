# app.py - Hybrid Mode with GeoPackage Upload and PDF Reports
from flask import Flask, render_template, request, jsonify, send_file
import geopandas as gpd
import warnings
import threading
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import filedialog
import tempfile
import os
from werkzeug.utils import secure_filename
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
import io
warnings.filterwarnings('ignore')

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200MB max

# Severity mapping
SEVERITY_MAP = {
    '1': 'Fatal', '2': 'Grievous', '3': 'Minor-Hospitalized',
    '4': 'Minor-Not Hospitalized', '5': 'No Injury',
    1: 'Fatal', 2: 'Grievous', 3: 'Minor-Hospitalized',
    4: 'Minor-Not Hospitalized', 5: 'No Injury'
}

# Store selected file paths and uploaded GPKG
selected_files = {'line_layer': None, 'point_layer': None}
uploaded_gpkg_path = None

@app.route('/')
def index():
    return render_template('index_tkinter.html')

@app.route('/browse-file', methods=['POST'])
def browse_file():
    """Open file browser using Tkinter for Shapefile/KML"""
    try:
        data = request.json
        layer_type = data.get('layer_type')
        mode = data.get('mode')
        
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        
        if mode == 'shapefile':
            filetypes = [("Shapefile", "*.shp")]
        elif mode == 'kml':
            filetypes = [("KML File", "*.kml")]
        else:
            return jsonify({'error': 'Invalid mode'}), 400
        
        file_path = filedialog.askopenfilename(
            title=f"Select {layer_type.capitalize()} Layer ({mode.upper()})",
            filetypes=filetypes
        )
        
        root.destroy()
        
        if not file_path:
            return jsonify({'error': 'No file selected'}), 400
        
        file_ext = file_path.lower().split('.')[-1]
        if mode == 'shapefile' and file_ext != 'shp':
            return jsonify({'error': 'Please select a .shp file'}), 400
        if mode == 'kml' and file_ext != 'kml':
            return jsonify({'error': 'Please select a .kml file'}), 400
        
        selected_files[f'{layer_type}_layer'] = file_path
        filename = os.path.basename(file_path)
        
        return jsonify({'success': True, 'filename': filename, 'path': file_path})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/upload-gpkg', methods=['POST'])
def upload_gpkg():
    """Upload GeoPackage file"""
    global uploaded_gpkg_path
    try:
        if 'gpkg_file' not in request.files:
            return jsonify({'error': 'No file provided'}), 400
        
        gpkg_file = request.files['gpkg_file']
        if gpkg_file.filename == '':
            return jsonify({'error': 'No file selected'}), 400
        
        if not gpkg_file.filename.endswith('.gpkg'):
            return jsonify({'error': 'File must be a .gpkg GeoPackage'}), 400
        
        # Save to temp location
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        filename = secure_filename(gpkg_file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        gpkg_file.save(filepath)
        
        uploaded_gpkg_path = filepath
        
        return jsonify({'success': True, 'filename': filename})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/list-layers', methods=['POST'])
def list_layers():
    """List layers in uploaded GeoPackage"""
    try:
        if not uploaded_gpkg_path or not os.path.exists(uploaded_gpkg_path):
            return jsonify({'error': 'No GeoPackage file uploaded'}), 400
        
        import fiona
        layers = fiona.listlayers(uploaded_gpkg_path)
        
        return jsonify({'layers': layers})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/get-columns', methods=['POST'])
def get_columns():
    """Get columns from point layer"""
    try:
        data = request.json
        mode = data.get('mode')
        
        if mode == 'geopackage':
            layer_name = data.get('layer_name')
            if not layer_name:
                return jsonify({'error': 'Layer name required'}), 400
            if not uploaded_gpkg_path:
                return jsonify({'error': 'No GeoPackage uploaded'}), 400
            
            point_gdf = gpd.read_file(uploaded_gpkg_path, layer=layer_name, rows=1)
        else:
            point_path = selected_files.get('point_layer')
            if not point_path:
                return jsonify({'error': 'Please select point layer first'}), 400
            point_gdf = gpd.read_file(point_path, rows=1)
        
        columns = [col for col in point_gdf.columns if col != 'geometry']
        return jsonify({'columns': columns})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/process', methods=['POST'])
def process():
    try:
        data = request.json
        buffer_size = float(data.get('buffer_size', 30))
        tier_column = data.get('tier_column', 'severity').strip()
        mode = data.get('mode')
        
        # Read layers based on mode
        if mode == 'geopackage':
            line_layer_name = data.get('line_layer_name')
            point_layer_name = data.get('point_layer_name')
            
            if not line_layer_name or not point_layer_name:
                return jsonify({'error': 'Please enter both layer names'}), 400
            if not uploaded_gpkg_path:
                return jsonify({'error': 'Please upload GeoPackage file'}), 400
            
            line_gdf = gpd.read_file(uploaded_gpkg_path, layer=line_layer_name)
            point_gdf = gpd.read_file(uploaded_gpkg_path, layer=point_layer_name)
        else:
            line_path = selected_files.get('line_layer')
            point_path = selected_files.get('point_layer')
            
            if not line_path or not point_path:
                return jsonify({'error': 'Please select both layers'}), 400
            
            line_gdf = gpd.read_file(line_path)
            point_gdf = gpd.read_file(point_path)
        
        if line_gdf.empty or point_gdf.empty:
            return jsonify({'error': 'One or both layers are empty'}), 400
        
        # Filter points by 'active' column if it exists
        if 'active' in point_gdf.columns:
            # Handle different types of active values
            point_gdf = point_gdf[
                (point_gdf['active'] == True) | 
                (point_gdf['active'] == 1) | 
                (point_gdf['active'] == '1') | 
                (point_gdf['active'].astype(str).str.lower() == 'true')
            ]
            print(f"Filtered to {len(point_gdf)} active points")
        
        if point_gdf.empty:
            return jsonify({'error': 'No active points found in point layer'}), 400
        
        # Check CRS
        if line_gdf.crs is None or point_gdf.crs is None:
            return jsonify({'error': 'Layers missing CRS information'}), 400
        
        original_line_crs = str(line_gdf.crs)
        original_point_crs = str(point_gdf.crs)
        
        if line_gdf.crs != point_gdf.crs:
            point_gdf = point_gdf.to_crs(line_gdf.crs)
        
        # Reproject to UTM if geographic
        is_geographic = line_gdf.crs.is_geographic
        
        if is_geographic:
            centroid = line_gdf.unary_union.centroid
            lon, lat = centroid.x, centroid.y
            utm_zone = int((lon + 180) / 6) + 1
            hemisphere = 'north' if lat >= 0 else 'south'
            utm_crs = f"+proj=utm +zone={utm_zone} +{hemisphere} +datum=WGS84 +units=m +no_defs"
            
            line_gdf_projected = line_gdf.to_crs(utm_crs)
            point_gdf_projected = point_gdf.to_crs(utm_crs)
            buffer_crs_info = f"UTM Zone {utm_zone}{hemisphere[0].upper()}"
        else:
            line_gdf_projected = line_gdf.copy()
            point_gdf_projected = point_gdf.copy()
            buffer_crs_info = "Original CRS"
        
        # Create buffers
        line_gdf_projected['buffer_geom'] = line_gdf_projected.geometry.buffer(buffer_size)
        
        # Find tier column
        tier_col_found = None
        for col in [tier_column, tier_column.lower(), tier_column.upper(), tier_column.capitalize()]:
            if col in point_gdf_projected.columns:
                tier_col_found = col
                break
        
        # Find unique points in buffer
        all_buffers_union = line_gdf_projected['buffer_geom'].unary_union
        unique_points_in_buffer = point_gdf_projected[
            point_gdf_projected.geometry.within(all_buffers_union)
        ].copy()
        total_unique_points = len(unique_points_in_buffer)
        
        # Overall tier counts with severity mapping
        overall_tier_counts = {}
        if tier_col_found and total_unique_points > 0:
            tier_counts = unique_points_in_buffer[tier_col_found].value_counts().to_dict()
            for key, count in tier_counts.items():
                severity_name = SEVERITY_MAP.get(key, str(key))
                overall_tier_counts[severity_name] = int(count)
        
        # Per-line analysis
        results_by_line = []
        
        for idx, line_row in line_gdf_projected.iterrows():
            buffer_geom = line_row['buffer_geom']
            points_in_buffer = point_gdf_projected[
                point_gdf_projected.geometry.within(buffer_geom)
            ]
            count = len(points_in_buffer)
            
            line_id = idx + 1
            line_name = None
            for name_col in ['name', 'Name', 'NAME', 'id', 'ID', 'fid']:
                if name_col in line_gdf_projected.columns:
                    line_name = str(line_row[name_col])
                    break
            if line_name is None:
                line_name = f"Line {line_id}"
            
            line_result = {
                "line_id": line_id,
                "line_name": line_name,
                "total_points": count
            }
            
            if tier_col_found and count > 0:
                tier_counts_line = points_in_buffer[tier_col_found].value_counts().to_dict()
                tier_counts_mapped = {}
                for key, cnt in tier_counts_line.items():
                    severity_name = SEVERITY_MAP.get(key, str(key))
                    tier_counts_mapped[severity_name] = int(cnt)
                line_result["tier_counts"] = tier_counts_mapped
            
            results_by_line.append(line_result)
        
        # Sort by total_points descending
        results_by_line.sort(key=lambda x: x['total_points'], reverse=True)
        
        # Convert to GeoJSON for map display
        line_geojson = line_gdf.to_crs('EPSG:4326').to_json()
        point_geojson = point_gdf.to_crs('EPSG:4326').to_json()
        points_in_buffer_geojson = unique_points_in_buffer.to_crs('EPSG:4326').to_json()
        
        # Create buffer polygon in WGS84 for map
        buffer_gdf = gpd.GeoDataFrame(
            geometry=[all_buffers_union],
            crs=line_gdf_projected.crs
        ).to_crs('EPSG:4326')
        buffer_geojson = buffer_gdf.to_json()
        
        # Save CSV
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        csv_filename = f'points_in_buffer_{timestamp}.csv'
        csv_path = f'uploads/{csv_filename}'
        
        os.makedirs('uploads', exist_ok=True)
        
        # Drop geometry and unnecessary KML columns
        points_csv = unique_points_in_buffer.drop(columns=['geometry'])
        
        # Remove KML-specific columns if they exist
        kml_columns = ['Name', 'description', 'timestamp', 'begin', 'end', 
                      'altitudeMode', 'tessellate', 'extrude', 'visibility', 
                      'drawOrder', 'icon']
        columns_to_drop = [col for col in kml_columns if col in points_csv.columns]
        if columns_to_drop:
            points_csv = points_csv.drop(columns=columns_to_drop)
            print(f"Removed KML columns: {columns_to_drop}")
        
        points_csv.to_csv(csv_path, index=False)
        
        return jsonify({
            'success': True,
            'total_points_in_buffer': total_unique_points,
            'buffer_size': buffer_size,
            'line_crs': original_line_crs,
            'point_crs': original_point_crs,
            'buffer_crs': buffer_crs_info,
            'was_reprojected': is_geographic,
            'line_count': len(line_gdf),
            'total_points': len(point_gdf),
            'tier_column': tier_col_found if tier_col_found else f"{tier_column} (not found)",
            'overall_tier_counts': overall_tier_counts,
            'results_by_line': results_by_line,
            'csv_download': csv_filename,
            'map_data': {
                'lines': line_geojson,
                'all_points': point_geojson,
                'points_in_buffer': points_in_buffer_geojson,
                'buffer': buffer_geojson
            }
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@app.route('/download/<filename>')
def download_file(filename):
    """Download CSV file"""
    try:
        return send_file(
            f'uploads/{filename}',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/download-gpkg', methods=['POST'])
def download_gpkg():
    """Download GeoPackage with all layers"""
    try:
        data = request.json
        
        # Get the stored result data paths from session or recreate
        mode = data.get('mode')
        buffer_size = float(data.get('buffer_size', 30))
        tier_column = data.get('tier_column', 'severity').strip()
        
        # Read layers based on mode
        if mode == 'geopackage':
            line_layer_name = data.get('line_layer_name')
            point_layer_name = data.get('point_layer_name')
            
            line_gdf = gpd.read_file(uploaded_gpkg_path, layer=line_layer_name)
            point_gdf = gpd.read_file(uploaded_gpkg_path, layer=point_layer_name)
        else:
            line_path = selected_files.get('line_layer')
            point_path = selected_files.get('point_layer')
            
            line_gdf = gpd.read_file(line_path)
            point_gdf = gpd.read_file(point_path)
        
        # Reproject if needed
        if line_gdf.crs != point_gdf.crs:
            point_gdf = point_gdf.to_crs(line_gdf.crs)
        
        # Filter points by 'active' column if it exists
        if 'active' in point_gdf.columns:
            point_gdf = point_gdf[
                (point_gdf['active'] == True) | 
                (point_gdf['active'] == 1) | 
                (point_gdf['active'] == '1') | 
                (point_gdf['active'].astype(str).str.lower() == 'true')
            ]
            print(f"GPKG Download: Filtered to {len(point_gdf)} active points")
        
        # Reproject to UTM if geographic
        is_geographic = line_gdf.crs.is_geographic
        
        if is_geographic:
            centroid = line_gdf.unary_union.centroid
            lon, lat = centroid.x, centroid.y
            utm_zone = int((lon + 180) / 6) + 1
            hemisphere = 'north' if lat >= 0 else 'south'
            utm_crs = f"+proj=utm +zone={utm_zone} +{hemisphere} +datum=WGS84 +units=m +no_defs"
            
            line_gdf_projected = line_gdf.to_crs(utm_crs)
            point_gdf_projected = point_gdf.to_crs(utm_crs)
        else:
            line_gdf_projected = line_gdf.copy()
            point_gdf_projected = point_gdf.copy()
        
        # Create buffers
        line_gdf_projected['buffer_geom'] = line_gdf_projected.geometry.buffer(buffer_size)
        
        # Find points in buffer
        all_buffers_union = line_gdf_projected['buffer_geom'].unary_union
        unique_points_in_buffer = point_gdf_projected[
            point_gdf_projected.geometry.within(all_buffers_union)
        ].copy()
        
        # Create temp GeoPackage
        temp_gpkg = tempfile.NamedTemporaryFile(delete=False, suffix='.gpkg')
        gpkg_path = temp_gpkg.name
        temp_gpkg.close()
        
        # Convert all to WGS84 for output
        line_gdf_output = line_gdf.to_crs('EPSG:4326')
        point_gdf_output = point_gdf.to_crs('EPSG:4326')
        points_in_buffer_output = unique_points_in_buffer.to_crs('EPSG:4326')
        
        # Remove KML columns from all outputs
        kml_columns = ['Name', 'description', 'timestamp', 'begin', 'end', 
                      'altitudeMode', 'tessellate', 'extrude', 'visibility', 
                      'drawOrder', 'icon']
        
        for gdf in [line_gdf_output, point_gdf_output, points_in_buffer_output]:
            columns_to_drop = [col for col in kml_columns if col in gdf.columns]
            if columns_to_drop:
                gdf.drop(columns=columns_to_drop, inplace=True)
        
        # Create buffer polygon
        buffer_gdf = gpd.GeoDataFrame(
            {'buffer_m': [buffer_size]},
            geometry=[all_buffers_union],
            crs=line_gdf_projected.crs
        ).to_crs('EPSG:4326')
        
        # Save layers to GeoPackage
        line_gdf_output.to_file(gpkg_path, layer='original_lines', driver='GPKG')
        point_gdf_output.to_file(gpkg_path, layer='all_points', driver='GPKG')
        points_in_buffer_output.to_file(gpkg_path, layer='points_in_buffer', driver='GPKG')
        buffer_gdf.to_file(gpkg_path, layer='buffer_zone', driver='GPKG')
        
        return send_file(
            gpkg_path,
            as_attachment=True,
            download_name='buffer_analysis.gpkg',
            mimetype='application/geopackage+sqlite3'
        )
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@app.route('/download-report', methods=['POST'])
def download_report():
    """Generate and download PDF report"""
    try:
        data = request.json
        
        # Extract report data
        report_data = {
            'line_layer': data.get('line_layer', 'N/A'),
            'point_layer': data.get('point_layer', 'N/A'),
            'points_in_buffer': data.get('points_in_buffer', 0),
            'buffer_size': data.get('buffer_size', 0),
            'line_features': data.get('line_features', 0),
            'total_points': data.get('total_points', 0),
            'tier_counts': data.get('tier_counts', {}),
            'line_crs': data.get('line_crs', 'N/A'),
            'point_crs': data.get('point_crs', 'N/A'),
            'was_reprojected': data.get('was_reprojected', False),
            'buffer_crs': data.get('buffer_crs', 'N/A')
        }

        # Create temp PDF
        temp_pdf = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
        pdf_path = temp_pdf.name
        temp_pdf.close()
        
        # Generate PDF
        doc = SimpleDocTemplate(pdf_path,
                                pagesize=letter,
                                rightMargin=72,
                                leftMargin=72,
                                topMargin=72,
                                bottomMargin=18)
        
        # Container for the 'Flowable' objects
        elements = []
        
        # Define styles
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=24,
            textColor=colors.HexColor('#1e40af'),
            spaceAfter=30,
            alignment=TA_CENTER
        )
        
        heading_style = ParagraphStyle(
            'CustomHeading',
            parent=styles['Heading2'],
            fontSize=16,
            textColor=colors.HexColor("#1b1b1b"),
            spaceAfter=12,
            alignment=TA_CENTER
        )
        

        
        # Generation date
        generated_text = f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

        def add_page_footer(canvas, doc):
            canvas.saveState()
            
            # Line above footer
            canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
            canvas.setLineWidth(0.8)
            canvas.line(72, 40, letter[0] - 72, 40)  # from left margin to right margin at 40pt from bottom
            
            # Footer text
            canvas.setFont("Helvetica", 9)
            canvas.setFillColor(colors.grey)
            canvas.drawString(72, 28, generated_text)                    # left side
            canvas.drawRightString(letter[0] - 72, 28, f"Page {doc.page}")  # right side: page number
            
            canvas.restoreState()
        
        # Title


        doc.build(elements, onFirstPage=add_page_footer, onLaterPages=add_page_footer)

        title = Paragraph("GIS Buffer Analysis Report", title_style)
        elements.append(title)
        
        # Input Layers Section
        elements.append(Paragraph("Input Layers", heading_style))
        input_data = [
            ['Line Layer:', report_data['line_layer']],
            ['Point Layer:', report_data['point_layer']],
            ['Line CRS:', report_data['line_crs']],
            ['Point CRS:', report_data['point_crs']]
        ]
        
        # if report_data['was_reprojected']:
        #     input_data.append(['Reprojected to:', report_data['buffer_crs']])
        
        input_table = Table(input_data, colWidths=[2*inch, 4*inch])
        input_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#e0e7ff')),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.black),
            ('ALIGN', (0, 0), (0, -1), 'RIGHT'),
            ('ALIGN', (1, 0), (1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTNAME', (1, 0), (1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 12),
            ('RIGHTPADDING', (0, 0), (-1, -1), 12),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        elements.append(input_table)
        elements.append(Spacer(1, 30))
        
        # Summary Statistics Section
        elements.append(Paragraph("Summary Statistics", heading_style))
        summary_data = [
            ['Metric', 'Value'],
            [f"No. of Accidents within Desired zone({report_data['buffer_size']}m)", f"{report_data['points_in_buffer']:,}"],
            ['Total No. of Accidents', f"{report_data['total_points']:,}"],
            # ['Buffer Size', f"{report_data['buffer_size']} meters"],
            ['No. of Road Segments', f"{report_data['line_features']:,}"]
            
        ]
        
        summary_table = Table(summary_data, colWidths=[3*inch, 3*inch])
        summary_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e40af')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 12),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 11),
            ('BACKGROUND', (0, 1), (-1, -1), colors.white),
            ('GRID', (0, 0), (-1, -1), 1, colors.grey),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ]))
        elements.append(summary_table)
        elements.append(Spacer(1, 30))
        elements.append(PageBreak())
        
        
        # Severity Distribution Section
        if report_data['tier_counts']:
            elements.append(Paragraph("Severity Distribution", heading_style))

            # === PIE CHART ===
            fig, ax = plt.subplots(figsize=(10, 10))

            # Keep the same order as your desired chart
            severity_order = ['Fatal', 'Grievous', 'Minor-Hospitalized',
                            'Minor-Not Hospitalized', 'No Injury']
            
            # Use the exact colors from your reference image
            colors_map = {
                'Fatal': '#dc2626',                    # red
                'Grievous': '#f97316',                 # orange
                'Minor-Hospitalized': '#eab308',       # yellow
                'Minor-Not Hospitalized': '#22c55e',   # green
                'No Injury': '#3b82f6'                 # blue
            }
            pie_colors = [colors_map[sev] for sev in severity_order 
                        if sev in report_data['tier_counts']]

            # Prepare data in the correct order
            labels = []
            values = []
            for sev in severity_order:
                if sev in report_data['tier_counts']:
                    labels.append(sev)
                    values.append(report_data['tier_counts'][sev])

            total = sum(values)

            # Create pie chart
            wedges, texts, autotexts = ax.pie(
                values,
                labels=None,  # we'll use legend instead
                # autopct=lambda pct: f'{pct:.0f}%\n({int(pct/100*total):,})' if pct > 0 else '',
                autopct='%1.1f%%',
                startangle=90,
                colors=pie_colors,
                textprops={'fontsize': 15, 'fontweight': 'bold', 'color': 'white'}
            )

            # Improve percentage text appearance
            for autotext in autotexts:
                autotext.set_color('white')
                autotext.set_fontsize(11)
                autotext.set_fontweight('bold')

            # Legend with clean labels
            ax.legend(
                wedges, 
                [f"{label}" for label in labels],
                title="Severity",
                loc="center left",
                bbox_to_anchor=(1, 0, 0.5, 1),
                fontsize=12
            )

            # ax.set_title('Accidents by Severity', fontsize=14, fontweight='bold', pad=20)

            plt.tight_layout()

            # Save to buffer
            img_buffer = io.BytesIO()
            plt.savefig(img_buffer, format='png', dpi=200, bbox_inches='tight', facecolor='white')
            img_buffer.seek(0)
            plt.close()

            # Add pie chart to PDF
            img = Image(img_buffer, width=6.5*inch, height=4.8*inch)
            elements.append(img)
            elements.append(Spacer(1, 20))

            # === TABLE BELOW PIE CHART ===
            table_data = [["Severity", "Count", "Percentage"]]
            
            for label, value in zip(labels, values):
                percentage = (value / total * 100) if total > 0 else 0
                table_data.append([
                    label,
                    f"{value:,}",
                    f"{percentage:.1f}%"
                ])

            # Stylish table (matching your image style)
            table = Table(table_data, colWidths=[3*inch, 1.3*inch, 1.3*inch])
            table.setStyle(TableStyle([
                # Header
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1e3a8a')),  # deep blue
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 12),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
                
                # Body
                ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
                ('FONTSIZE', (0, 1), (-1, -1), 11),
                ('GRID', (0, 0), (-1, -1), 1.2, colors.HexColor('#e5e7eb')),
                ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f8fafc')),
                
                # Alternate row coloring (optional subtle)
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#ffffff'), colors.HexColor('#f1f5f9')]),
                
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 1), (-1, -1), 10),
                ('BOTTOMPADDING', (0, 1), (-1, -1), 10),
            ]))

            elements.append(table)
            elements.append(Spacer(1, 30))
        
        # Build PDF
        doc.build(elements)
        
        return send_file(
            pdf_path,
            as_attachment=True,
            download_name=f'buffer_analysis_report_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf',
            mimetype='application/pdf'
        )
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

def open_browser():
    """Open browser after short delay"""
    import time
    time.sleep(1.5)
    webbrowser.open('http://127.0.0.1:5000')

# if __name__ == '__main__':
#     threading.Thread(target=open_browser, daemon=True).start()
    
#     print("=" * 60)
#     print("GIS Buffer Analysis Tool")
#     print("=" * 60)
#     print("Server starting at: http://127.0.0.1:5000")
#     print("Browser will open automatically...")
#     print("Press Ctrl+C to stop the server")
#     print("=" * 60)
    
#     app.run(debug=False, port=5000)
if __name__ == "__main__":
    app.run(host='0.0.0.0', port=5000)
# if __name__ == "__main__":
#     port = int(os.environ.get("PORT", 5000))  # Railway sets $PORT automatically

#     app.run(host="0.0.0.0", port=port, debug=False)

