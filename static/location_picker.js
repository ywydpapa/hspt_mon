(function () {
  function initLocationPicker(config) {
    var addressInput = document.getElementById(config.addressInputId);
    var latInput = document.getElementById(config.latInputId);
    var lngInput = document.getElementById(config.lngInputId);
    var searchBtn = document.getElementById(config.searchBtnId);
    var resultsBox = document.getElementById(config.resultsBoxId);
    var statusEl = document.getElementById(config.statusId);
    var mapEl = document.getElementById(config.mapElId);
    var googleLinkEl = document.getElementById(config.googleLinkId);

    if (!addressInput || !latInput || !lngInput || !searchBtn || !resultsBox || !statusEl || !mapEl) {
      return;
    }

    var mapInstance = null;
    var markerInstance = null;
    var googleMap = null;
    var googleMarker = null;

    function updateGoogleLink(lat, lng, query) {
      if (!googleLinkEl) return;
      if (lat != null && lng != null && lat !== "" && lng !== "") {
        googleLinkEl.href = "https://www.google.com/maps/search/?api=1&query=" + encodeURIComponent(lat + "," + lng);
      } else if (query) {
        googleLinkEl.href = "https://www.google.com/maps/search/?api=1&query=" + encodeURIComponent(query);
      } else {
        googleLinkEl.href = "https://www.google.com/maps";
      }
    }

    function updateStatus(lat, lng) {
      if (lat !== "" && lng !== "" && !isNaN(Number(lat)) && !isNaN(Number(lng))) {
        statusEl.textContent = "선택된 좌표: " + Number(lat).toFixed(6) + ", " + Number(lng).toFixed(6);
      } else {
        statusEl.textContent = "주소를 검색하거나 지도에서 위치를 클릭해 주세요.";
      }
      updateGoogleLink(lat, lng, addressInput.value.trim());
    }

    function setCoordinates(lat, lng, label) {
      var fixedLat = Number(lat).toFixed(6);
      var fixedLng = Number(lng).toFixed(6);
      latInput.value = fixedLat;
      lngInput.value = fixedLng;
      if (label) {
        addressInput.value = label;
      }
      updateStatus(fixedLat, fixedLng);
      showPinOnMap(Number(fixedLat), Number(fixedLng));
    }

    function showPinOnMap(lat, lng) {
      mapEl.hidden = false;
      if (window.google && window.google.maps && googleMap) {
        var pos = { lat: lat, lng: lng };
        googleMap.setCenter(pos);
        googleMap.setZoom(15);
        if (!googleMarker) {
          googleMarker = new google.maps.Marker({ position: pos, map: googleMap });
        } else {
          googleMarker.setPosition(pos);
        }
        return;
      }

      if (typeof window.L === "undefined") {
        mapEl.innerHTML =
          '<div class="picker-fallback-note">선택된 위치: ' +
          lat.toFixed(6) + ", " + lng.toFixed(6) +
          " (오프라인 상태에서도 좌표가 정상 저장됩니다)</div>";
        return;
      }

      if (!mapInstance) {
        mapInstance = window.L.map(mapEl).setView([lat, lng], 15);
        window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
          attribution: "&copy; OpenStreetMap contributors",
          maxZoom: 18
        }).addTo(mapInstance);

        mapInstance.on("click", function (ev) {
          setCoordinates(ev.latlng.lat, ev.latlng.lng, null);
        });
      } else {
        mapInstance.setView([lat, lng], 15);
      }

      if (!markerInstance) {
        markerInstance = window.L.marker([lat, lng]).addTo(mapInstance);
      } else {
        markerInstance.setLatLng([lat, lng]);
      }

      setTimeout(function () {
        if (mapInstance) mapInstance.invalidateSize();
      }, 60);
    }

    function renderResults(items) {
      resultsBox.innerHTML = "";
      if (!items || items.length === 0) {
        resultsBox.innerHTML = '<div class="picker-empty">검색 결과가 없습니다. 다른 주소로 다시 검색해 주세요.</div>';
        resultsBox.hidden = false;
        return;
      }

      items.forEach(function (item) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "picker-result-item";
        btn.textContent = item.display_name;
        btn.addEventListener("click", function () {
          setCoordinates(item.latitude, item.longitude, item.display_name);
          resultsBox.hidden = true;
        });
        resultsBox.appendChild(btn);
      });
      resultsBox.hidden = false;
    }

    function runAddressSearch() {
      var q = addressInput.value.trim();
      if (!q) {
        statusEl.textContent = "검색할 주소를 먼저 입력해 주세요.";
        addressInput.focus();
        return;
      }

      searchBtn.disabled = true;
      searchBtn.textContent = "검색 중...";
      fetch("/api/geocode?q=" + encodeURIComponent(q))
        .then(function (res) {
          if (!res.ok) throw new Error("Geocode failed");
          return res.json();
        })
        .then(function (data) {
          renderResults(data.items || []);
        })
        .catch(function () {
          resultsBox.innerHTML = '<div class="picker-empty">주소 검색 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.</div>';
          resultsBox.hidden = false;
        })
        .finally(function () {
          searchBtn.disabled = false;
          searchBtn.textContent = "주소 검색";
        });
    }

    searchBtn.addEventListener("click", runAddressSearch);
    addressInput.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        runAddressSearch();
      }
    });
    addressInput.addEventListener("input", function () {
      updateGoogleLink(latInput.value, lngInput.value, addressInput.value.trim());
    });

    if (window.google && window.google.maps && window.google.maps.places) {
      var initialLat = latInput.value ? Number(latInput.value) : 37.5665;
      var initialLng = lngInput.value ? Number(lngInput.value) : 126.978;
      mapEl.hidden = false;
      googleMap = new google.maps.Map(mapEl, {
        center: { lat: initialLat, lng: initialLng },
        zoom: latInput.value ? 15 : 7
      });
      googleMap.addListener("click", function (ev) {
        setCoordinates(ev.latLng.lat(), ev.latLng.lng(), null);
      });
      var autocomplete = new google.maps.places.Autocomplete(addressInput);
      autocomplete.addListener("place_changed", function () {
        var place = autocomplete.getPlace();
        if (place && place.geometry && place.geometry.location) {
          setCoordinates(
            place.geometry.location.lat(),
            place.geometry.location.lng(),
            place.formatted_address || place.name || addressInput.value
          );
        }
      });
    } else if (latInput.value && lngInput.value) {
      showPinOnMap(Number(latInput.value), Number(lngInput.value));
    }

    updateStatus(latInput.value, lngInput.value);
  }

  window.initHsptLocationPicker = initLocationPicker;
})();
