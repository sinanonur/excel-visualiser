# Excel Data Science Visualizer

A comprehensive web-based tool for exploring and visualizing Excel datasets with automatic data type detection, list/set column expansion, and interactive plotting capabilities.

## Features

### 🔍 **Data Exploration**
- Upload Excel (.xlsx, .xls, .xlsm) or CSV/TSV files through a drag-and-drop interface
- Pick the sheet to analyse in multi-sheet workbooks
- Finds the table in a report: skips titles, notes and repeated headers, fills merged cells, leaves out total rows that add up
- Reads European and US numbers, currency, percentages and both day/month orders; keeps identifiers such as `00729` as text
- Says what it changed and what is in doubt. **Import settings** lets you pick the header row and change the reading without uploading again
- Automatic data type detection (numeric, categorical, text, datetime, boolean), including dates stored as text
- Data preview with pagination, column sorting and search across all columns
- Reloading the page resumes the loaded dataset

### 🩺 **Data Profile**
- Per-column statistics, mini histograms and most frequent values
- Missing-value and duplicate-row counts
- Data-quality alerts: mixed types (e.g. `26,6,` in a numeric column), constant or empty columns, outliers, skew, high cardinality, highly correlated columns
- **Show rows** on an alert opens exactly the rows behind it, which can be exported
- Strongest correlations between numeric columns

### 📋 **Smart List/Set Detection**
- Automatically detects columns containing lists `[item1, item2, ...]` or sets `{item1, item2, ...}`
- Expand them into one true/false column per item (for filtering and counting) or one column per position

### 🔍 **Advanced Data Filtering**
- **Categorical Filters**: Select specific categories to include
- **Numeric Filters**: Set min/max thresholds with interactive sliders
- **Text Filters**: Contains or regular expression, optionally excluding matches
- **Boolean Filters**: Filter by true/false values
- **Date Filters**: From/to date range
- **Multiple Filters**: Combine filters; each is summarised as a removable chip
- **Export**: Download the filtered (or full) data as CSV or Excel

### 🧮 **Pivot Table**
- Group by one or two columns, optionally across a third; count, sum, mean, median, minimum or maximum
- Dates grouped by day, month, quarter or year; months and weekdays in calendar order
- Follows the active filters; download as CSV or Excel

### 📊 **Interactive Visualizations**
- **Histograms, Box Plots, Violin Plots**: Distributions, optionally split by a category
- **Bar Charts**: Counts per category, split by a second category (grouped/stacked), or a numeric column aggregated per category (mean, sum, median, min, max, count)
- **Pie Charts**: Category shares with small slices grouped as "Other"
- **Scatter Plots**: Colour by category, optional linear trendline with R²
- **Line Charts**: Numeric columns over time, grouped by day/week/month/quarter/year
- **Correlation Heatmap**: Pearson or Spearman
- **Custom Graph (AI)**: Describe a plot in plain language (see [LLM_README.md](LLM_README.md))
- **Filter-Aware Plotting**: All visualizations respect active filters

### 🛠 **Column Management**
- Manual data type override that converts the values and reports any that could not be converted
- Column expansion for list/set data
- Real-time column statistics

## Using the App From Other Computers

By default the app only answers on the computer it runs on. To let others on the same network use it, start it in shared mode:

| How you start it | Shared mode |
|---|---|
| Standalone package | `./launch.sh --shared` or `launch.bat --shared`, then open `http://<computer-name>:5001` |
| From source | `python start_backend.py --shared` (or set `EXCEL_VISUALIZER_SHARED=1` before any launcher), then open `http://<computer-name>:3000` |

There is no login: anyone who can reach the computer can see the loaded file. Use shared mode only on a network you trust. On Windows, allow the firewall prompt for private networks only.

## 🚀 Quick Installation

Choose your operating system:

| Platform | Command |
|----------|---------|
| **Linux** | `chmod +x install-linux.sh && ./install-linux.sh` |
| **macOS** | `chmod +x install-macos.sh && ./install-macos.sh` |
| **Windows** | Double-click `install-windows.bat` |

### ▶️ Start the Application

| Platform | Command |
|----------|---------|
| **Linux/macOS** | `./run.sh start` |
| **Windows** | Double-click `run.bat` |

**🌐 Access**: http://localhost:3000 (opens automatically)

**📖 Need help?** See [QUICK_START.md](QUICK_START.md) or [INSTALLATION.md](INSTALLATION.md)

---

## Manual Installation (Advanced Users)

<details>
<summary>Click to expand manual installation steps</summary>

### Prerequisites
- Python 3.11, 3.12 or 3.13
- Node.js 14+
- 4GB RAM (8GB recommended)

### Backend Setup
```bash
# Create virtual environment with Python 3.11+
python3.11 -m venv venv
# OR
python3.12 -m venv venv

source venv/bin/activate  # Linux/macOS
venv\Scripts\activate.bat # Windows

# Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# Start backend
cd backend
python app.py
```

### Frontend Setup
```bash
# Install dependencies
npm install

# Start frontend
npm start
```

</details>

## Usage

1. **Start the Application**
   - Run the backend: `python start_backend.py` (runs on http://localhost:5001)
   - Run the frontend: `./start_frontend.sh` (runs on http://localhost:3000)
   - Open your browser to `http://localhost:3000`

2. **Upload Your Excel File**
   - Drag and drop your .xlsx or .xls file
   - The system will automatically detect column types and list structures

3. **Explore Your Data**
   - **Data Preview**: View your data with column type indicators
   - **Column Management**: Adjust data types and expand list columns
   - **Filters**: Apply advanced filters to focus on specific data subsets
   - **Visualizations**: Create interactive plots based on your (filtered) data

4. **Filter Your Data (Optional)**
   - Navigate to the "Filters" tab
   - Set categorical selections, numeric ranges, or text patterns
   - Apply filters and see real-time row count updates
   - Clear individual filters or all filters at once

5. **Generate Visualizations**
   - Select appropriate plot types based on your column data types
   - Choose columns for visualization
   - Configure plot options (e.g., stacked vs. grouped bar charts)

## Data Type Detection

The system automatically detects:
- **Numeric**: Integer and floating-point numbers
- **Categorical**: Limited unique values or small unique ratio
- **Text**: High variability text data
- **DateTime**: Date and time formats
- **Boolean**: True/false values
- **Lists/Sets**: Columns containing `[...]` or `{...}` formatted data

## List/Set Column Expansion

When the system detects columns containing list or set data (e.g., `[apple, banana, cherry]`), you can expand them into separate columns:
- Each item in the list becomes a new column
- Original column structure is preserved
- Supports both Python list `[...]` and set `{...}` formats

## API Endpoints

### Backend API (Flask)
- `POST /upload`: Upload and process Excel files
- `GET /column-info`: Get current column information
- `POST /update-column-type`: Update column data type
- `POST /expand-column`: Expand list/set columns
- `GET /filter-options/<column>`: Get filtering options for a column
- `POST /apply-filters`: Apply filters to the dataset
- `POST /clear-filters`: Clear all active filters
- `GET /filter-status`: Get current filter status
- `POST /plot`: Generate interactive plots (respects active filters)
- `GET /data-preview`: Get paginated data preview (respects active filters)

## Technology Stack

### Backend
- **Flask**: Web framework
- **Pandas**: Data processing and analysis
- **Plotly**: Interactive plotting
- **OpenPyXL**: Excel file processing
- **NumPy**: Numerical computations

### Frontend
- **React**: User interface
- **Material-UI**: Component library
- **Plotly.js**: Interactive plotting
- **Axios**: HTTP client
- **React Dropzone**: File upload

## Project Structure

```
excel-visualiser/
├── backend/
│   └── app.py              # Flask API server
├── src/
│   ├── components/
│   │   ├── FileUpload.js   # File upload component
│   │   ├── DataPreview.js  # Data preview table
│   │   ├── ColumnManager.js # Column type management
│   │   └── PlotGenerator.js # Visualization interface
│   ├── App.js              # Main application component
│   ├── index.js            # Application entry point
│   └── index.css           # Global styles
├── public/
│   └── index.html          # HTML template
├── requirements.txt        # Python dependencies
├── package.json           # Node.js dependencies
├── start_backend.py       # Backend startup script
└── start_frontend.sh      # Frontend startup script
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

## License

MIT License - see LICENSE file for details

## Troubleshooting

### Common Issues

**Backend won't start**
- Ensure Python 3.7+ is installed
- Check if all requirements are installed: `pip install -r requirements.txt`
- Verify port 5000 is available

**Frontend won't start**
- Ensure Node.js 14+ is installed
- Clear node_modules and reinstall: `rm -rf node_modules && npm install`
- Check if port 3000 is available

**File upload fails**
- Ensure the file is a valid Excel format (.xlsx, .xls)
- Check file size limits
- Verify backend server is running

**Plots not generating**
- Ensure selected columns match the plot type requirements
- Check column data types are correctly detected
- Verify backend API is accessible