document.addEventListener('DOMContentLoaded', function() {
    function loadStations() {
        fetch('data/DELHI_METRO_DATA.csv')
            .then(response => {
                if (!response.ok) {
                    throw new Error('Network response was not ok');
                }
                return response.text();
            })
            .then(csv => {
                console.log('CSV file fetched successfully');
                Papa.parse(csv, {
                    header: true,
                    complete: function(results) {
                        console.log('CSV parsed successfully', results.data);
                        populateDatalist(results.data);
                    },
                    error: function(error) {
                        console.error('Error parsing CSV:', error);
                    }
                });
            })
            .catch(error => {
                console.error('Error fetching CSV:', error);
            });
    }

    function populateDatalist(data) {
        const datalist = document.getElementById('datalistOptions');
        datalist.innerHTML = ''; // Clear any existing options
        data.forEach(row => {
            const option = document.createElement('option');
            option.value = row.Station;
            datalist.appendChild(option);
        });
        console.log('Datalist populated successfully');
    }

    loadStations();
    function getSelectedStation() {
        const input = document.getElementById('stationInput');
        const selectedStation = input.value;
        console.log('Selected Station:', selectedStation);

    document.getElementById('getMapButton').addEventListener('click', getSelectedStation);
});
