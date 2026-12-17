import 'package:flutter_riverpod/flutter_riverpod.dart';

/// App text in Somali and English. Somali is the default: the app's users are Somali-speaking
/// parents and drivers. One class, plain getters, no code generation.
class Strings {
  final bool so;
  const Strings(this.so);

  String _(String somali, String english) => so ? somali : english;

  // ---- general
  String get appName => 'RAAD';
  String get retry => _('Isku day mar kale', 'Try again');
  String get cancel => _('Jooji', 'Cancel');
  String get save => _('Kaydi', 'Save');
  String get send => _('Dir', 'Send');
  String get confirm => _('Xaqiiji', 'Confirm');
  String get close => _('Xir', 'Close');
  String get loading => _('Waa la soo rarayaa…', 'Loading…');
  String get noConnection => _(
    'Lama xiriiri karo server-ka RAAD. Hubi internet-kaaga.',
    'Could not reach the RAAD server. Check your connection.',
  );
  String get somethingWrong => _('Wax baa khaldamay.', 'Something went wrong.');
  String get notAvailable => _('Lama hayo', 'Not available');
  String get today => _('Maanta', 'Today');
  String get tomorrow => _('Berri', 'Tomorrow');
  String get yesterday => _('Shalay', 'Yesterday');
  String get language => _('Luqadda', 'Language');
  String get somali => 'Soomaali';
  String get english => 'English';

  // ---- auth
  String get identifierLabel =>
      _('Email ama lambarka taleefanka', 'Email or phone number');
  String get passwordLabel => _('Furaha sirta ah', 'Password');
  String get signIn => _('Gal', 'Sign in');
  String get signOut => _('Ka bax', 'Sign out');
  String get signInSubtitle =>
      _('La soco baska ardayda si toos ah', 'Follow the school bus, live');
  String get changePasswordTitle =>
      _('Beddel furaha sirta ah', 'Change your password');
  String get changePasswordIntro => _(
    'Waxaad ku gashay furo ku-meel-gaar ah. Dooro mid cusub si aad u sii wadato.',
    'You signed in with a temporary password. Choose a new one to continue.',
  );
  String get newPassword => _('Furaha cusub', 'New password');
  String get repeatPassword =>
      _('Ku celi furaha cusub', 'Repeat the new password');
  String get passwordsDiffer =>
      _('Labada furo isma laha.', 'The two passwords do not match.');
  String get passwordTooShort =>
      _('Furuhu waa inuu ka badnaadaa 8 xaraf.', 'Use at least 8 characters.');
  String get unsupportedRole => _(
    'Akoonkan laguma isticmaali karo app-ka. Shaqaalaha RAAD waxay isticmaalaan app.raadsystems.tech.',
    'This account cannot use the mobile app. RAAD staff use app.raadsystems.tech.',
  );
  String get sessionExpired => _(
    'Fadhigaagu wuu dhacay. Mar kale gal.',
    'Your session expired. Please sign in again.',
  );

  // ---- navigation
  String get navHome => _('Bogga hore', 'Home');
  String get navFinance => _('Biilasha', 'Finance');
  String get navHistory => _('Taariikhda', 'History');
  String get navNotifications => _('Ogeysiisyada', 'Notifications');
  String get navProfile => _('Akoonka', 'Profile');
  String get navToday => _('Maanta', 'Today');
  String get navTrips => _('Safarrada', 'Trips');
  String get navMore => _('Wax kale', 'More');

  // ---- parent absence & finance
  String get reportAbsence =>
      _('Yaa la soo marin maanta', 'Report absence today');
  String get absenceTitle => _('Maqnaanshaha Ilmaha', 'Child Absence');
  String get absencePrompt => _(
    'Ma doonaysaa in baska uusan maanta soo marin ilmahaaga?',
    'Do you want the bus to skip pickup for your child today?',
  );
  String get absenceReasonHint =>
      _('Sababta maqnaanshaha (ikhtiyaari ah)', 'Reason for absence (optional)');
  String get absenceSuccess => _(
    'Maqnaanshaha si guul leh ayaa loo diiwaangeliyay. Darwalka waa la ogeysiiyay.',
    'Absence recorded successfully. The driver has been notified.',
  );
  String get markedAbsentToday =>
      _('Maqan maanta (Yaa la soo marin)', 'Absent today (Skip pickup)');
  String get financeTitle => _('Biilasha & Lacagaha', 'Fees & Invoices');
  String get totalDueLabel => _('Wadarta Guud', 'Total Due');
  String get totalPaidLabel => _('La Bixiyay', 'Total Paid');
  String get balanceDueLabel => _('Dhiman', 'Balance Due');
  String get noInvoices => _('Weli biilal laguma yeelan', 'No invoices yet');
  String get paymentReceipts =>
      _('Rasiidhada Lacag-bixinta', 'Payment Receipts');
  String get noPaymentsRecorded =>
      _('Weli lacag lagama diiwaangelin', 'No payments recorded yet');
  String get invoiceStatusPaidText => _('Waa la bixiyay', 'Paid');
  String get invoiceStatusUnpaidText => _('Wali lama bixin', 'Unpaid');
  String get invoiceStatusPartialText => _('Qayb baa la bixiyay', 'Partial');
  String get invoiceStatusOverdueText => _('Wuu dhaaftay', 'Overdue');
  String get monthlyFeePerChild => _('Lacagta Bisha', 'Monthly Fee');
  String get driverAbsentNotice =>
      _('Arday Maqan (Yaa la soo marin)', 'Absent Student (Skip pickup)');
  String get driverAbsentSkipBanner => _(
    'FIIRO GAAR AH: Waalidka ayaa diiwaangeliyay inaan ilmaha la soo marin maanta (MAQAN)!',
    'NOTICE: Parent reported absence today. Skip this pickup!',
  );

  // ---- trip status
  String tripStatus(String status) {
    switch (status) {
      case 'scheduled':
        return _('La qorsheeyay', 'Scheduled');
      case 'in_progress':
        return _('Safar ayuu ku jiraa', 'On trip');
      case 'interrupted':
        return _('Waa la hakiyay', 'Interrupted');
      case 'completed':
        return _('Wuu dhammaaday', 'Completed');
      case 'cancelled':
        return _('Waa la joojiyay', 'Cancelled');
      default:
        return status;
    }
  }

  String tripType(String type) => type == 'morning'
      ? _('Subaxnimo', 'Morning')
      : _('Galabnimo', 'Afternoon');

  String get noTripNow =>
      _('Baska hadda safar kuma jiro', 'The bus is not on a trip now');
  String get cancelledReason => _('Sababta', 'Reason');
  String get plannedDeparture => _('Waqtiga bixitaanka', 'Planned departure');

  // ---- parent
  String get myChildren => _('Carruurtayda', 'My children');
  String get noChildren => _(
    'Wali carruur laguma xirin akoonkaaga. La xiriir dugsiga.',
    'No children are linked to your account yet. Contact the school.',
  );
  String get bus => _('Baska', 'Bus');
  String get route => _('Jidka', 'Route');
  String get pickupStop => _('Goobta qaadista', 'Pickup stop');
  String get dropoffStop => _('Goobta dejinta', 'Dropoff stop');
  String get noAssignment => _(
    'Ilmahan wali bas looma qoondeyn.',
    'This child has not been assigned to a bus yet.',
  );
  String get noBusYet => _('Bas wali looma qoondeyn', 'No bus assigned yet');
  String get trackBus => _('La soco baska', 'Track the bus');
  String get liveLocation => _('Goobta baska', 'Bus location');
  String get live => _('Toos', 'Live');
  String get busOnTripNow =>
      _('Basku hadda wuu socdaa', 'The bus is on its way');
  String get todaysTrips => _('Safarrada maanta', "Today's trips");
  String get noTripsToday => _('Maanta safar ma jiro', 'No trips today');
  String get latestNotification =>
      _('Ogeysiiskii u dambeeyay', 'Latest notification');
  String get trackingOnlyOnTrip => _(
    'Goobta baska waxaa la arki karaa marka uu safar ku jiro oo keliya.',
    'The bus location is shown only while it is on a trip.',
  );
  String get waitingForPosition =>
      _('Waxaa la sugayaa goobta baska…', 'Waiting for the bus location…');
  String get tripEnded => _('Safarku wuu dhammaaday.', 'The trip has ended.');
  String get trackingDenied => _(
    'Goobta baska hadda lama heli karo.',
    'The bus location is not available right now.',
  );
  String get connectionLost => _(
    'Xiriirkii wuu go\'ay. Dib ayaa loo xirayaa…',
    'Connection lost. Reconnecting…',
  );
  String lastUpdated(String when) =>
      _('Markii u dambeysay: $when', 'Last updated: $when');
  String get staleLocation =>
      _('Goobtani waa mid hore', 'This location may be out of date');
  String get noGpsFix =>
      _('Basku wali GPS ma helin', 'The bus has no GPS fix yet');
  String distanceToStop(String distance) =>
      _('$distance ayuu u jiraa goobtaada', '$distance from your stop');
  String speed(String kph) =>
      _('Xawaaraha: $kph km/saacaddii', 'Speed: $kph km/h');
  String get mapUnavailable => _(
    'Khariidadda lama heli karo. Goobta hoos ayaa lagu muujiyay.',
    'The map is unavailable. The location is shown below.',
  );
  String get historyTitle => _('Taariikhda safarrada', 'Trip history');
  String get historyNote => _(
    'Halkan waxaa ka muuqda safarrada baska ilmahaaga. RAAD ma diiwaangeliso in ilmuhu fuulay iyo in kale.',
    "These are the trips of your child's bus. RAAD does not record whether a child boarded.",
  );
  String get noHistory => _('Wali safar ma jiro', 'No trips yet');
  String get watchVideo => _('Daawo muuqaalka baska', 'Watch the bus camera');

  // ---- notifications
  String get transportTab => _('Baska', 'Bus');
  String get schoolTab => _('Dugsiga', 'School');
  String get noNotifications => _('Ogeysiis ma jiro', 'No notifications');
  String get markAllRead => _('Dhammaan akhri', 'Mark all read');
  String get safetyAdasBadge =>
      _('DIGNIIN DEGDEG AH / ADAS', 'CRITICAL ADAS ALERT');
  String get watchLiveCctv =>
      _('Daawo Kaamirada Tooska ah', 'Watch Live CCTV');
  String notificationTitle(
    String type,
    String? kind,
    String fallback, {
    String? alarmType,
  }) {
    switch (kind ?? type) {
      case 'trip_started':
        return _('Safarkii baska wuu bilaabmay', 'The bus trip has started');
      case 'trip_completed':
        return _('Safarkii baska wuu dhammaaday', 'The bus trip has ended');
      case 'approaching_stop':
        return _('Basku wuu soo dhow yahay', 'The bus is approaching');
      case 'arrived_org':
        return _('Basku wuu gaaray dugsiga', 'The bus has arrived at school');
      case 'trip_cancelled':
        return _('Safar waa la joojiyay', 'A trip was cancelled');
      case 'cover_assigned':
        return _('Waxaad beddeleysaa darawal kale', 'You are covering a bus');
      case 'safety_alert':
        switch (alarmType) {
          case 'pedestrian_collision':
            return _(
              'Khatar: qof lugaynaya ayaa baska hortiisa ku dhow',
              'ADAS Alert: Pedestrian Collision Warning (PCW)',
            );
          case 'forward_collision':
            return _(
              'Khatar: baska wuxuu ku dhow yahay inuu ku dhaco wax ka horreeya',
              'ADAS Alert: Forward Collision Warning (FCW)',
            );
          case 'lane_departure':
            return _(
              'Baska wuu ka leexday laynkiisa waddada',
              'ADAS Alert: Lane Departure Warning (LDW)',
            );
          case 'headway':
            return _(
              'Baska wuxuu aad ugu dhow yahay gaadiidka ka horreeya',
              'ADAS Alert: Headway Warning (HMW)',
            );
          case 'sos':
            return _(
              'Badhanka gargaarka degdegga ah (SOS) ayaa la riixay',
              'EMERGENCY: SOS Button Pressed!',
            );
          case 'collision':
            return _(
              'Baska waxaa ku dhacay shil',
              'WARNING: Bus Collision Reported!',
            );
          case 'rollover':
            return _(
              'Baska wuu rogmaday',
              'WARNING: Bus Rollover Reported!',
            );
          case 'fatigue':
            return _(
              'Darawalka waxaa ka muuqda daal ama lulmo',
              'DSM Alert: Driver Fatigue / Drowsiness',
            );
          default:
            return fallback.isNotEmpty
                ? fallback
                : _('Digniin Badbaado oo Degdeg ah', 'Critical Safety Alert');
        }
      default:
        return fallback;
    }
  }

  String? notificationBody(String type, String? kind, {String? alarmType}) {
    switch (kind ?? type) {
      case 'trip_started':
        return _(
          'Baska ilmahaaga wuu dhaqaaqay.',
          "Your child's bus has set off.",
        );
      case 'trip_completed':
        return _(
          'Baska ilmahaaga safarkiisii wuu dhammeeyay.',
          "Your child's bus has finished its trip.",
        );
      case 'approaching_stop':
        return _(
          'Baska dugsigu wuxuu ku dhow yahay gurigaaga.',
          'The school bus is approaching your home.',
        );
      case 'arrived_org':
        return _(
          'Baskii wuxuu si nabad ah ku tagay dugsiga.',
          'The bus has arrived safely at school.',
        );
      case 'safety_alert':
        return _(
          'Digniin degdeg ah ayaa ka timid kaamirada iyo nidaamka badbaadada baska. Taabo si aad u daawato kaamirada tooska ah.',
          'Critical safety alert detected by the bus camera/safety system. Tap to watch the live camera.',
        );
      default:
        return null;
    }
  }

  // ---- driver
  String get myTrips => _('Safarradayda', 'My trips');
  String get upcoming => _('Kuwa soo socda', 'Upcoming');
  String get past => _('Kuwii hore', 'Past');
  String get startTrip => _('Bilow safarka', 'Start trip');
  String get endTrip => _('Dhammee safarka', 'End trip');
  String get startTripConfirm =>
      _('Ma bilaabaysaa safarkan hadda?', 'Start this trip now?');
  String get endTripConfirm =>
      _('Ma dhammeynaysaa safarkan?', 'End this trip?');
  String get coverBadge => _('Beddel', 'Cover');
  String get coverNote => _(
    'Safarkan waxaad ku beddeleysaa darawal kale.',
    'You are standing in for another driver on this trip.',
  );
  String get tripDetails => _('Faahfaahinta safarka', 'Trip details');
  String get stops => _('Goobaha', 'Stops');
  String get passengers => _('Ardayda', 'Students');
  String get noPassengers =>
      _('Arday laguma qorin safarkan', 'No students on this trip');
  String get crew => _('Shaqaalaha baska', 'Bus crew');
  String get noCrew => _('Shaqaale lama qorin', 'No crew recorded');
  String get you => _('Adiga', 'You');
  String get substitute => _('Beddel', 'Substitute');
  String get documents => _('Dukumentiyadayda', 'My documents');
  String get noDocuments =>
      _('Dukumenti lama diiwaangelin', 'No documents recorded');
  String get compliant => _('Wax walba waa sax', 'Everything is in order');
  String get notCompliant =>
      _('Dukumenti ayaa maqan ama dhacay', 'A document is missing or expired');
  String expiresOn(String day) => _('Wuu dhacayaa: $day', 'Expires: $day');
  String daysLeft(int days) => days < 0
      ? _('Wuu dhacay', 'Expired')
      : _('$days maalmood ayaa u haray', '$days days left');
  String get unavailability =>
      _('Maalmaha aanan shaqeyn karin', 'My unavailability');
  String get reportUnavailability =>
      _('Sheeg inaadan iman karin', 'Report unavailability');
  String get unavailabilityNote => _(
    'Xafiiska ayaa la ogeysiinayaa si beddel loo diyaariyo.',
    'The office is told so that cover can be arranged.',
  );
  String get firstDay => _('Maalinta koowaad', 'First day');
  String get lastDay => _('Maalinta u dambeysa', 'Last day');
  String get reason => _('Sababta', 'Reason');
  String get note => _('Faahfaahin (ikhtiyaari)', 'Note (optional)');
  String unavailabilityReason(String reason) {
    switch (reason) {
      case 'sick':
        return _('Xanuun', 'Sick');
      case 'personal':
        return _('Arrin shakhsi ah', 'Personal');
      case 'training':
        return _('Tababar', 'Training');
      default:
        return _('Wax kale', 'Other');
    }
  }

  String get withdraw => _('Ka noqo', 'Withdraw');
  String get withdrawn => _('Waa laga noqday', 'Withdrawn');
  String get covered => _('Beddel waa la helay', 'Cover arranged');
  String get noUnavailability =>
      _('Waxba lama diiwaangelin', 'Nothing recorded');
  String get incidents => _('Dhacdooyinka', 'Incidents');
  String get reportIncident => _('Soo sheeg dhacdo', 'Report an incident');
  String get noIncidents => _(
    'Dhacdo aad soo sheegtay ma jirto',
    'You have not reported any incident',
  );
  String get incidentTitle => _('Maxaa dhacay?', 'What happened?');
  String get incidentDescription => _('Faahfaahin', 'Details');
  String get incidentCategory => _('Nooca', 'Type');
  String get incidentSeverity => _('Culayska', 'Severity');
  String get incidentTrip => _('Safarka (ikhtiyaari)', 'Trip (optional)');
  String get titleTooShort =>
      _('Qor ugu yaraan 3 xaraf.', 'Write at least 3 characters.');
  String incidentCategoryName(String category) {
    switch (category) {
      case 'accident':
        return _('Shil', 'Accident');
      case 'breakdown':
        return _('Baskii oo xumaaday', 'Breakdown');
      case 'medical':
        return _('Caafimaad', 'Medical');
      case 'behaviour':
        return _('Dhaqan', 'Behaviour');
      case 'near_miss':
        return _('Shil ku dhowaaday', 'Near miss');
      case 'delay':
        return _('Daahid', 'Delay');
      case 'student_left_behind':
        return _('Arday laga tegay', 'Student left behind');
      default:
        return _('Wax kale', 'Other');
    }
  }

  String severityName(String severity) {
    switch (severity) {
      case 'low':
        return _('Yar', 'Low');
      case 'high':
        return _('Sare', 'High');
      case 'critical':
        return _('Aad u daran', 'Critical');
      default:
        return _('Dhexe', 'Medium');
    }
  }

  String incidentStatus(String status) {
    switch (status) {
      case 'open':
        return _('Waa la helay', 'Received');
      case 'investigating':
        return _('Waa la baarayaa', 'Being looked into');
      case 'resolved':
        return _('Waa la xalliyay', 'Resolved');
      case 'closed':
        return _('Waa la xiray', 'Closed');
      default:
        return status;
    }
  }

  String get sent => _('Waa la diray', 'Sent');
  String get profile => _('Akoonkayga', 'My account');
  String get phone => _('Taleefan', 'Phone');
  String get email => 'Email';
  String get roleParent => _('Waalid', 'Parent');
  String get roleDriver => _('Darawal', 'Driver');
  String get roleOrgAdmin => _("Maamulaha hay'adda", 'Organization admin');
  String roleName(String role) => switch (role) {
    'driver' => roleDriver,
    'parent' => roleParent,
    'org_admin' => roleOrgAdmin,
    _ => role,
  };

  // ---- appearance
  String get appearance => _('Muuqaalka', 'Appearance');
  String get themeSystem => _('Taleefan', 'Phone');
  String get themeLight => _('Iftiin', 'Light');
  String get themeDark => _('Mugdi', 'Dark');

  // ---- organization admin (ADR-0062)
  String get navOverview => _('Guudmar', 'Overview');
  String get navAlerts => _('Digniinaha', 'Alerts');
  String get adminOverviewTitle =>
      _("Guudmarka hay'adda", 'Organization overview');
  String get adminNeedsAttention => _('U baahan fiiro', 'Needs attention');
  String get adminAllClear =>
      _('Wax fiiro u baahan ma jiraan.', 'Nothing needs attention.');
  String adminUncoveredTrips(int n) => _(
    '$n safar oo aan darawal lahayn maanta',
    '$n trip(s) without a driver today',
  );
  String adminOpenAlerts(int n) =>
      _('$n digniin badbaado oo furan', '$n open safety alert(s)');
  String get adminFleet => _('Gaadiidka', 'Fleet');
  String get adminPeople => _('Dadka iyo jidadka', 'People and routes');
  String get adminVehicles => _('Basaska', 'Buses');
  String get adminOnlineNow => _('Hadda xiriirsan', 'Online now');
  String get adminTripsInProgress => _('Safarro socda', 'Trips in progress');
  String get adminStudents => _('Ardayda', 'Students');
  String get adminDrivers => _('Darawallada', 'Drivers');
  String get adminRoutes => _('Jidadka', 'Routes');
  String get adminOnlineBuses =>
      _('Basaska hadda xiriirsan', 'Buses online now');
  String get adminNoBusOnline =>
      _('Bas xiriirsan ma jiro hadda.', 'No bus is online right now.');
  String adminShowingOf(int shown, int total) =>
      _('$shown ka mid ah $total', 'Showing $shown of $total');
  String get adminTodayTitle => _('Hawlgalka maanta', "Today's operations");
  String get adminNoTripsToday =>
      _('Maanta safar ma qorsheysna.', 'No trips are planned today.');
  String get adminClosedToday => _('Maanta waa fasax', 'Closed today');
  String adminTripCount(int n) => _('$n safar', '$n trip(s)');
  String get adminNoDriver => _('Darawal ma leh', 'No driver');
  String get adminCrew => _('Shaqaalaha', 'Crew');
  String get adminSubstitute => _('Beddel', 'Substitute');
  String get adminAbsent => _('Ma joogo', 'Absent');
  String adminUncoveredReason(String reason) => switch (reason) {
    'driver_inactive' => _('Darawalku ma shaqeeyo', 'Driver is not active'),
    'driver_unavailable' => _(
      'Darawalku ma joogo maanta',
      'Driver is unavailable today',
    ),
    'driver_not_compliant' => _(
      'Dukumentiyada darawalka ma dhammeystirna',
      'Driver documents are not in order',
    ),
    _ => reason,
  };
  String get adminAlertsTitle => _('Digniinaha badbaadada', 'Safety alerts');
  String get adminNoAlerts => _('Digniin furan ma jirto.', 'No open alerts.');
  String get adminCritical => _('Degdeg', 'Critical');
  String get adminLateAlert => _('Si daahsan ayaa loo helay', 'Received late');
  String adminOccurrences(int n) => _('$n jeer', '$n times');
  String adminAlertStatus(String status) => switch (status) {
    'open' => _('Furan', 'Open'),
    'acknowledged' => _('Waa la arkay', 'Acknowledged'),
    _ => status,
  };
  String alarmTypeName(String type) => switch (type) {
    'sos' => _('Baaq degdeg ah (SOS)', 'SOS'),
    'overspeed' => _('Xawaare dheeraad ah', 'Overspeed'),
    'fatigue' => _('Daal darawal', 'Driver fatigue'),
    'power_cut' => _("Korontada oo go'day", 'Power cut'),
    'camera_fault' => _('Cillad kamarad', 'Camera fault'),
    'collision' => _('Shil', 'Collision'),
    'rollover' => _('Rogmasho', 'Rollover'),
    'illegal_door_open' => _('Albaab si khaldan u furmay', 'Door opened'),
    _ => type,
  };
  String get adminManageOnWeb => _(
    'Wax ka beddelka iyo maamulka buuxa waxaa laga sameeyaa app.raadsystems.tech.',
    'Changes and full management are done at app.raadsystems.tech.',
  );
  // ---- admin management (Users, Fleet, Dispatch)
  String get adminNavUsers => _('Dadka', 'Users');
  String get adminNavFleet => _('Gaadiidka', 'Fleet');
  String get adminNavDispatch => _('Safarrada', 'Dispatch');

  String get adminTabDrivers => _('Darawallada', 'Drivers');
  String get adminTabParents => _('Waalidiinta', 'Parents');
  String get adminTabStudents => _('Ardayda', 'Students');

  String get adminAddDriver => _('Ku dar darawal', 'Add driver');
  String get adminAddParent => _('Diiwaangeli waalid', 'Register parent');
  String get adminEnrollStudent => _('Qor arday', 'Enroll student');
  String get adminAddVehicle => _('Ku dar bas', 'Add vehicle');

  String get adminPlateNo => _('Taargada', 'Plate number');
  String get adminLabel =>
      _('Magaca baska (ikhtiyaari)', 'Label / Bus name (optional)');
  String get adminCapacity => _('Kuraasta', 'Capacity');
  String get adminFullName => _('Magaca oo buuxa', 'Full name');
  String get adminPhone => _('Telefoon', 'Phone number');
  String get adminEmail => _('Email (ikhtiyaari)', 'Email (optional)');
  String get adminLicenseNo => _('Lambarka laysinka', 'License number');
  String get adminAdmissionNo =>
      _('Lambarka aqoonsiga / Dugsiga', 'Admission / Student ID');
  String get adminGender => _('Jinsiga', 'Gender');
  String get adminMale => _('Lab', 'Male');
  String get adminFemale => _('Dheddig', 'Female');

  String get adminStatusActive => _('Shaqeynaya', 'Active');
  String get adminStatusInactive => _('Joogsaday', 'Inactive');
  String get adminStatusMaintenance => _('Dayactir', 'Maintenance');
  String get adminStatusWithdrawn => _('Ka baxay', 'Withdrawn');
  String get adminStatusGraduated => _('Qalin-jabiyay', 'Graduated');

  String get adminDeviceLinked => _('Qalab ku xiran', 'Device linked');
  String get adminNoDeviceLinked => _('Qalab kuma xirna', 'No device linked');
  String get adminLinkDevice => _('Ku xir qalab', 'Link device');
  String get adminAssignDeviceTitle =>
      _('Ku xir qalabka baska', 'Link IoT Device to Bus');
  String get adminSelectDevice =>
      _('Dooro qalabka terminal-ka', 'Select device terminal');
  String get adminTrackLive => _('Toos u eeg', 'Live Track');

  String get adminTempPasswordTitle =>
      _('Furaha ku-meel-gaarka ah', 'Temporary Password');
  String get adminTempPasswordMsg => _(
    'Sii furahan isticmaalaha si uu u galo. Furahan dib dambe looma arki karo.',
    'Give this temporary password to the user. It cannot be viewed again.',
  );
  String get adminCopied => _('Waa la koobiyeeyay', 'Copied to clipboard');

  String get adminRoutesTitle => _('Jidadka dugsiga', 'School Routes');
  String get adminActiveTripsTitle => _('Safarrada maanta', "Today's Trips");
  String adminStopsCount(int n) => _('$n goobood', '$n stops');

  String get gpsFromBus => _(
    'Goobta baska waxaa laga helaa qalabka baska ku rakiban, ma aha taleefankaaga.',
    'The bus location comes from the device on the bus, not from your phone.',
  );

  // ---- 5-Pillar Org Admin Navigation (Compact, uniform, perfectly aligned)
  String get adminNavPillarLive => _('Daba-gal', 'Live');
  String get adminNavPillarTrips => _('Safarro', 'Trips');
  String get adminNavPillarFinance => _('Maaliyad', 'Finance');
  String get adminNavPillarRoutes => _('Khadad', 'Routes');
  String get adminNavPillarStaff => _('Shaqaale', 'Staff');

  // ---- Pillar 1: ERP Finance
  String get adminFinanceOverviewTitle => _('Xisaabaadka & Qaansheegyada', 'School ERP Finance');
  String get adminTotalBilled => _('La dalacay', 'Billed');
  String get adminTotalCollected => _('La qabtay', 'Collected');
  String get adminTotalOutstanding => _('Deyn dhiman', 'Outstanding');
  String get adminIssueInvoice => _('Soo saar biilasha bisha', 'Generate Invoices');
  String get adminGenerateMonthlyInvoices => _('Soo saar biilasha bisha', 'Generate Monthly Invoices');
  String get adminGenerateInvoicesConfirm => _('Ma hubtaa inaad biilasha bishan u soo saarto dhammaan waalidiinta?', 'Generate invoices for all parents for this month?');
  String get adminInvoicesGenerated => _('Biilashii bisha waa la soo saaray', 'Monthly invoices generated successfully');
  String get adminParentInvoicesTitle => _('Biilasha Waalidiinta', 'Parent Invoices');
  String get adminChildrenEnrolled => _('carruur', 'children');
  String get adminRecordPayment => _('Qabo lacag', 'Record Payment');
  String get adminInvoiceList => _('Biilasha Waalidiinta', 'Parent Invoices');
  String get adminInvoiceNumber => _('Lambarka qaansheegta', 'Invoice #');
  String get adminAmountDollars => _(r'Cadadka ($)', r'Amount ($)');
  String get emptyState => _('Waxba lagama helin', 'No records found');
  String get adminPaymentMethod => _('Habka lacag-bixinta', 'Payment Method');
  String get adminSelectStudent => _('Dooro ardayga', 'Select Student');
  String get adminSelectParent => _('Dooro waalidka', 'Select Parent');
  String get adminPeriod => _('Muddada / Bisha', 'Period (YYYY-MM)');
  String get adminDueDate => _('Waqtiga ugu dambeeya', 'Due Date');
  String get adminReference => _('Tixraaca / Reference', 'Reference (optional)');
  String get adminReferenceCode => _('Tixraaca / Reference', 'Reference (optional)');
  String get allFieldsRequired => _('Fadlan buuxi dhammaan meelaha bannaan', 'All fields are required');
  String get adminSelectBus => _('Dooro baska', 'Select bus');
  String get adminNotes => _('Faahfaahin dheeraad ah', 'Notes (optional)');
  String get adminInvoiceStatusPaid => _('Waa la bixiyay', 'Paid');
  String get adminInvoiceStatusPartial => _('Qayb Bixiyay', 'Partial');
  String get adminFilterPartial => _('Qayb Bixiyay (Partial)', 'Partially Paid');
  String get adminFilterAllBuses => _('Dhammaan Basaska (All Buses)', 'All Buses');
  String get adminFilterBus => _('Dooro Baska', 'Filter by Bus');
  String get adminInvoiceStatusPending => _('Dhiman', 'Pending');
  String get adminInvoiceStatusOverdue => _('Dhaaftay', 'Overdue');
  String get adminInvoiceStatusCancelled => _('La joojiyay', 'Cancelled');

  // ---- Pillar 2: Live Tracking & Intercom
  String get adminFleetMapTitle => _('Daba-galka Basaska Tooska ah', 'Live Fleet Map');
  String get adminSelectBusToInspect => _('Taabo bas si aad u eegto', 'Tap a bus to inspect');
  String get adminWatchLiveCamera => _('Kaamirada Tooska ah', 'Watch Live Video');
  String get adminWatchLiveVideos => _('Daawo Kaamirooyinka (Live)', 'Watch Live Videos');
  String get adminDriverLabel => _('Darawalka', 'Driver');
  String get adminDriverUnassigned => _('Lama qoondeyn', 'Unassigned');
  String get adminSpeedLabel => _('Xawaaraha', 'Speed');
  String get adminSpeedStopped => _('0 km/h · Istaagan', '0 km/h · Stopped');
  String get adminSpeedOffline => _('0 km/h · Demisan', '0 km/h · Offline');
  String adminSpeedMoving(int speed) => '$speed km/h · Socda';
  String get adminStatusOnline => _('Toos (Online)', 'Online');
  String get adminStatusOffline => _('Demisan (Offline)', 'Offline');
  String get adminHoldToTalk => _('Riix oo hayso si aad ula hadasho', 'Hold to Talk');
  String get adminTransmitting => _('Darawalka wuu ku maqlayaa...', 'Transmitting to Driver...');
  String get adminListening => _('Darawalka dhegeyso...', 'Listening to Driver...');
  String get adminIntercomReady => _('Intercom diyaar ah', 'Intercom Ready');
  String adminCameraChannel(int ch) => 'Channel $ch';
  String get adminNoDeviceLinkedMessage => _('Baskaan wax qalab ah kuma xirna.', 'No device is linked to this vehicle.');
  String get adminOfflineBusNotice => _('Baskan hadda wuu demisan yahay (Offline). Waxaad arkaysaa goobtii ugu dambaysay.', 'This bus is offline. Showing last reported position.');
  String get adminLastSeenAt => _('Goobtii ugu dambeysay', 'Last seen location');
  String get adminFrontCamera => _('Dhinaca Hore', 'Front Road');
  String get adminCabinCamera => _('Gudaha Baska', 'Cabin');
  String get adminDoorCamera => _('Albaabka', 'Door');
  String get adminRearCamera => _('Dhinaca Dambe', 'Rear');
  String get adminIntercomTitle => _('Two-Way Intercom', 'Two-Way Intercom');
  String get adminIntercomTalkToDriver => _('La hadal darawalka', 'Talk to Driver');
  String get adminIntercomPushToTalk => _('Riix si aad ula hadasho', 'Push to Talk');
  String get adminIntercomConnected => _('Xiriirka codku wuu furan yahay', 'Voice call connected');
  String get adminIntercomConnecting => _('Waa la xiriirinayaa...', 'Connecting voice call...');
  String get adminIntercomDisconnect => _('Jar xiriirka', 'End Call');
  String get adminNoBusesOnRoad => _('Waqtigan xaadirka ah ma jiraan basas safar ku jira.', 'No buses are currently on a trip.');
  String get adminDeviceLinkedSuccess => _('Qalabka si guul leh ayaa loogu xiray baska', 'Device linked to vehicle successfully');
  String get adminTerminalId => _('Terminal ID', 'Terminal ID');
  String get adminNoDeviceAttached => _('Baskan laguma xirin qalabka MDVR/GPS-ka', 'No MDVR/GPS device attached to this bus');
  String get adminCameraOffline => _('Kaamirada baska hadda signal ma hayso', 'Camera has no video signal');

  // ---- Pillar 3: Trips & Operations Search
  String get adminTripsTitle => _('Safarrada Dugsiga', 'School Trips');
  String get adminSearchBus => _('Raadi taargo ama magaca baska...', 'Search plate or bus name...');
  String get adminFilterAll => _('Dhammaan', 'All');
  String get adminFilterInProgress => _('Socda', 'In Progress');
  String get adminFilterScheduled => _('Qorsheysan', 'Scheduled');
  String get adminFilterCompleted => _('Dhammaaday', 'Completed');
  String get adminStartTripAction => _('Bilaaw safarka', 'Start Trip');
  String get adminEndTripAction => _('Dhammee safarka', 'End Trip');
  String get adminTripDetails => _('Faahfaahinta Safarka', 'Trip Details');
  String get adminScheduleTripAction => _('Abuur Safar Cusub', 'Schedule New Trip');
  String get adminSelectRoute => _('Dooro khadka', 'Select Route');
  String get adminTripTypeMorning => _('Subax (Morning)', 'Morning');
  String get adminTripTypeAfternoon => _('Galab (Afternoon)', 'Afternoon');
  String get adminTripType => _('Nooca Safarka', 'Trip Type');
  String get adminTripDate => _('Taariikhda Safarka', 'Trip Date');

  // ---- Pillar 4: Routes & Stops
  String get adminRoutesManagementTitle => _('Waddooyinka & Hakadyada', 'Routes & Stops');
  String get adminCreateNewRoute => _('Abuur khad cusub', 'Create Route');
  String get adminRouteNameLabel => _('Magaca khadka', 'Route Name');
  String get adminRouteCodeLabel => _('Koodhka khadka (ikhtiyaari)', 'Route Code (optional)');
  String get adminAddStopTitle => _('Ku dar hakad cusub', 'Add Stop');
  String get adminStopNameLabel => _('Magaca hakadka', 'Stop Name');
  String get adminLatitude => _('Latitude', 'Latitude');
  String get adminLongitude => _('Longitude', 'Longitude');
  String get adminSequence => _('Kala horreynta', 'Sequence');
  String get adminFetchBusGps => _('Soo qaado GPS-ka Baska', 'Use Live Bus GPS');
  String get adminGeofenceRadius => _('Radius-ka Hakadka (Mitir)', 'Geofence Radius (Meters)');

  // ---- Pillar 5: Staff & Crew
  String get adminStaffManagementTitle => _('Shaqaalaha & Xiridda Basaska', 'Staff & Bus Crew');
  String get adminCreateStaffMember => _('Ku dar shaqaale cusub', 'Add Staff Member');
  String get adminStaffRoleDriver => _('Darawal', 'Driver');
  String get adminStaffRoleAttendant => _('Kalkaaliye', 'Attendant');
  String get adminAssignCrewToBus => _('U qoondee bas', 'Assign Crew to Bus');
  String get adminSelectVehicle => _('Dooro baska', 'Select Bus');
  String get adminSelectDriver => _('Dooro darawalka', 'Select Driver');
  String get adminSelectAttendant => _('Dooro kalkaaliyaha (ikhtiyaari)', 'Select Attendant (optional)');
  String get adminBusCrewAssigned => _('Shaqaalaha baska waa la xiray', 'Bus crew assigned successfully');

  // ---- Student Attendance & Stop Geotagging
  String get attendance => _('Xaadirinta', 'Attendance');
  String get attendanceTitle => _('Xaadirinta Ardayda', 'Student Attendance');
  String get present => _('Imaaday', 'Present');
  String get absent => _('Maqan', 'Absent');
  String get markPresent => _('Xaadir', 'Boarded');
  String get markAbsent => _('Maqan', 'Absent');
  String get welcomeBack => _('Soo dhawoow', 'Welcome back');
  String get signInToContinue => _('Gal si aad u sii wadato', 'Sign in to continue');
  String get loginTagline => _('KU SOCO • AMAAN • DHEXDA', 'TRACK • SAFE • CONNECTED');
  String collectedOfBilled(int paid, int total) =>
      _('$paid ka mid ah $total qaansheeg waa la bixiyay', '$paid of $total invoices paid');
  String invoicesCount(int n) => _('$n qaansheeg', '$n invoice${n == 1 ? '' : 's'}');
  String overdueCount(int n) => _('$n dib u dhacay', '$n overdue');
  String get driver => _('Darawalka', 'Driver');
  String get noPlate => _('Bas aan taargo lahayn', 'Bus without a plate');
  String get notSet => _('Aan la cayimin', 'Not set');
  String get notAssigned => _('Aan la qoondeyn', 'Not assigned');
  String get departure => _('Bixitaanka', 'Departure');
  String get newTrip => _('Abuur safar', 'New trip');
  String get busStudents => _('Ardayda baska', 'Bus students');
  String tripsTodayCount(int n) => _('$n safar maanta', '$n trip${n == 1 ? '' : 's'} today');
  String get forgotPassword => _('Ma illowday erayga sirta?', 'Forgot password?');
  String get forgotTitle => _('Erayga sirta dib u hel', 'Reset your password');
  String get forgotExplain => _(
    'Ku qor lambarkaaga ama email-kaaga. Maamulaha iskuulkaaga ayaa erayga sirta dib kuu dejin kara oo ku siin doona mid ku meel gaar ah.',
    'Enter your phone number or email. Your school administrator can reset your password and give you a temporary one.',
  );
  String get forgotCopy => _('Koobi codsiga', 'Copy the request');
  String get forgotCopied => _('La koobiyeeyay. U dir maamulaha iskuulkaaga.', 'Copied. Send it to your school administrator.');
  String forgotMessage(String who) => _(
    'Fadlan erayga sirta RAAD ee $who dib ii deji.',
    'Please reset my RAAD password: $who',
  );
  String get noticesTitle => _('Fariimaha lacagta', 'Payment messages');
  String get noticesHint => _(
    'Ku dheji fariinta xaqiijinta lacagta (EVC/Zaad/Sahal). Nidaamku wuxuu u kaydinayaa waalidka lambarkiisa.',
    'Paste the money confirmation message (EVC/Zaad/Sahal). RAAD matches the sender\'s number to a parent.',
  );
  String get noticesSend => _('Dir fariinta', 'Send message');
  String get noticesEmpty => _('Weli fariin ma jirto', 'No messages yet');
  String get noticesApplied => _('La diiwaangeliyay', 'Recorded');
  String get noticesReview => _('Dib u eeg', 'Needs review');
  String get noticesRejected => _('La diiday', 'Rejected');
  String get noticesDuplicate => _('Fariintan hore ayaa loo helay', 'This message was already received');
  String get noticesReject => _('Ma aha lacag iskuulka ah', 'Not a school payment');
  String get noticesRejectReason => _('Sababta (loo baahan yahay)', 'Reason (required)');
  String get peopleTitle => _('Ardayda & Waalidiinta', 'Students & parents');
  String get peopleStudents => _('Ardayda', 'Students');
  String get peopleParents => _('Waalidiinta', 'Parents');
  String get search => _('Raadi', 'Search');
  String peopleDisableConfirm(String n) => _('Ma damisaa $n?', 'Disable $n?');
  String peopleActivateConfirm(String n) => _('Ma shidaa $n?', 'Re-activate $n?');
  String get chooseStopTitle => _('Joogsiga ilmaha', 'Pickup stop');
  String get chooseStopHint => _(
        'Dooro meel ka mid ah kuwa baska maraya, ama u isticmaal goobtaada hadda. Darawalka waa la ogeysiinayaa.',
        'Pick one of the bus stops, or use where you are now. The driver is told.',
      );
  String get useMyLocation => _('Isticmaal goobtayda hadda', 'Use my location');
  String get useMyLocationConfirm => _('Goobtaada hadda ma ka dhigaa joogsiga ilmaha?', 'Make where you are now the pickup stop?');
  String get stopSaved => _('Joogsiga waa la keydiyay', 'Pickup stop saved');
  String get changeStop => _('Beddel joogsiga', 'Change stop');
  String get planWeek => _('Jadwal usbuuc', 'Plan the week');
  String get planWeekHint => _('Dooro maalmaha iyo waqtiyada, hal mar ayaa loo sameynayaa.', 'Pick the days and runs; they are all planned at once.');
  String get planCreate => _('Samee safarada', 'Create trips');
  String planResult(int made, int skipped) => _(
        '$made safar ayaa la sameeyay, $skipped waa laga booday.',
        '$made trips created, $skipped skipped.',
      );
  String get absenceExplain => _(
        'Marka aad tan diiwaangeliso, darawalka waa lagu ogeysiin doonaa inuusan ilmahaaga maanta ka qaadin joogsigiisa.',
        'Once you save this, the driver is told not to wait for your child at the stop today.',
      );
  String get absenceReasonExample => _('Tusaale: Xanuun, fasax qoys', 'For example: illness, family leave');
  String get absenceDefaultNote => _('Waalidka: ilmaha maanta ma soo koraan', 'Parent: child will not ride today');
  String get absenceConfirm => _('Xaqiiji maqnaanshaha', 'Confirm absence');
  String get chooseRoute => _('Fadlan dooro khadka', 'Please choose a route');
  String get tripCreated => _('Safarka waa la abuuray', 'Trip created');
  String get financeCardTitle => _('Biilasha & Lacagaha Bisha', 'Bills & monthly payments');
  String get financeNoBillsYet => _('Wali biil lagu qorin', 'No bills yet');
  String get financeAllPaid => _('Dhammaan biilasha waa la bixiyay', 'All bills are paid');
  String financeBalanceDue(String amount) => _('Lacag dhiman: \$$amount', 'Balance due: \$$amount');
  String get financeStatusTitle => _('Xaaladda Lacagaha', 'Payment status');
  String get financeSettled => _('Bixiyay', 'Paid');
  String absentBanner(int n) => _(
        '$n arday ayaa waalidkood ku yidhi maanta ma soo koraan. Ka bood joogsigooda.',
        '$n student(s) will not ride today, their parents say. Skip their stops.',
      );
  String get attendanceStats => _('Xaaladda Xaadirinta', 'Attendance Summary');
  String get attendanceSaved => _('Xaadirinta waa la keydiyay', 'Attendance saved');
  String get assignStudentStop => _('Qoondayso Goobta Ardayga', 'Assign Student Stop');
  String get captureCurrentLocation => _('Qabo Goobta Hadda (GPS)', 'Capture Current GPS');
  String get studentStopAssigned => _('Goobta ardayga waa la keydiyay', 'Student stop assigned successfully');
  String get proximityNotice500m => _('Gacan-wareegga digniinta (500m goor hore)', 'Proximity geofence radius (500m alert)');
  String get attendanceReport => _('Warbixinta Xaadirinta', 'Attendance Report');
  String get attendanceReportTitle => _('Warbixinta Xaadirinta Ardayda', 'Student Attendance Report');
  String get attendanceRate => _('Heerka Xaadirinta', 'Attendance Rate');
  String get filterByStudent => _('Ku raadi ardayga...', 'Search by student name...');
  String get markedAt => _('Waqtiga', 'Marked At');
  String get selectStudent => adminSelectStudent;
  String get filterByDate => _('Taariikhda', 'Date');
  String get capturePhoneGps => _('Qabo GPS-ka Telka', 'Capture Phone GPS');
  String get gpsCaptured => _('Goobta GPS-ka telka waa la qabtay', 'Phone GPS location captured');
  String get enableGpsPrompt => _('Fadlan shid oo ogolow GPS-ka telkaaga', 'Please enable location services on your device');
  String get markAllPresent => _('Xaadir dhammaan', 'Mark All Present');
  String get allStudents => _('Dhammaan', 'All');
  String get noPassengersYet => _('Ma jiraan arday ku qoran safarkan', 'No students assigned to this trip');
  String get todayAttendanceNote => _('Halkan toos uga qaad xaadirinta safarka', 'Take attendance directly for this trip');
  String get markAllPresentConfirm => _('Dhammaan ardayda safarkan ma u calaamadinaysaa in ay joogaan?', 'Mark all students in this trip as present?');

  // ---- Alerts Dismiss / Resolve & Bulk Bus Finance & Route Stops
  String get adminResolveAlert => _('Waa la xaliyay (Xir)', 'Resolve Alert');
  String get adminFalseAlarm => _('Digniin been ah', 'False Alarm');
  String get adminAcknowledgeAlert => _('Waa la arkay', 'Acknowledge');
  String get adminHideForNow => _('Qari hadda', 'Hide for now');
  String get adminSafetyAlertsTitle => _('Digniinaha Badbaadada', 'Safety Alerts');
  String get adminNoOpenAlerts => _('Ma jiraan digniino furan', 'No active alerts');
  String get adminBulkPayBus => _('Dhamaan baskan u qabo lacagta', 'Mark All Bus Invoices Paid');
  String get adminViewStops => _('Eeg Hakadyada', 'View Stops');

  // ---- Account security (ADR-0019)
  String get accountSecurity => _('Amniga Akoonka', 'Account Security');
  String get sessionsTitle => _('Fadhiyada furan', 'Active sessions');
  String get noSessions => _('Ma jiraan sessions firfircoon', 'No active sessions found');
  String get revokeSessionTitle => _('Xir Device-kan?', 'Sign out this device?');
  String get revokeSessionBody => _(
    'Device-kani mar dambe ma geli karo app-ka ilaa uu mar kale galado.',
    'This device will be signed out and must log in again to access the app.',
  );
  String get revokeSessionConfirm => _('Haa, Xir', 'Yes, Sign out');
  String get revokeSessionAction => _('Xir', 'Sign out');
  String get passwordChanged => _(
    'Furaha sirta ah waa la beddelay.',
    'Password updated.',
  );
  String get currentPassword => _('Furaha sirta ah ee hadda', 'Current password');
  String get currentPasswordRequired => _(
    'Fadlan geli furahaaga sirta ah ee hadda.',
    'Enter your current password.',
  );
  String get changePasswordVoluntaryIntro => _(
    'Dooro password cusub si aad akoonkaaga ugu ammaansho.',
    'Choose a new password to keep your account secure.',
  );
}

/// 'so' or 'en'.
final languageProvider = StateProvider<String>((ref) => 'so');

final stringsProvider = Provider<Strings>(
  (ref) => Strings(ref.watch(languageProvider) == 'so'),
);
