(function () {
    'use strict';

    const app = angular.module('libraryApp');
    const actions = {
        checkout: {
            label: 'Check out book',
            instructions: 'Select the member who will borrow this copy.',
            notice: 'Book checked out.'
        },
        borrow: {
            label: 'Borrow book',
            instructions: 'This starts a 14-day loan on your member account. You can check the due date in My loans.',
            notice: 'Book borrowed. See My loans for the due date.'
        },
        reserve: {
            label: 'Reserve book',
            instructions: 'Add this title to your reservations. Check My reservations to see when a copy is ready.',
            notice: 'Reservation placed.'
        },
        remove: {
            label: 'Delete book',
            instructions: 'This removes the book from the catalog.',
            notice: 'Book deleted from the catalog.'
        }
    };

    app.controller('CatalogController', [
        '$q', '$timeout', '$document', '$filter', 'currentUser', 'SessionService', 'BookService', 'CirculationService', 'UserService', 'Api', 'Notice',
        function ($q, $timeout, $document, $filter, currentUser, SessionService, BookService, CirculationService, UserService, Api, Notice) {
            const vm = this;
            const date = $filter('date');
            let allBooks = [];
            let requestVersion = 0;
            let readyBooks = new Set();
            let reservationVersion = 0;

            vm.user = currentUser;
            vm.isStaff = SessionService.isStaff(currentUser);
            vm.books = [];
            vm.filters = { search: '', category: null, format: '' };
            vm.sort = 'title';
            vm.today = date(new Date(), 'yyyy-MM-dd');
            vm.notice = Notice.take('catalog');

            function loadReadyBooks() {
                const version = ++reservationVersion;
                return CirculationService.reservations().then(function (holds) {
                    if (version === reservationVersion) {
                        readyBooks = new Set(holds.filter((hold) => hold.status === 'ready').map((hold) => hold.book_id));
                    }
                }).catch(() => undefined);
            }

            vm.load = function (refreshCatalog) {
                const version = ++requestVersion;
                const search = (vm.filters.search || '').trim();
                const category = vm.filters.category || '';
                const pdfOnly = vm.filters.format === 'pdf';
                const filtered = Boolean(search || category);
                const fullList = (refreshCatalog || !vm.summary || !filtered) ? BookService.list() : $q.resolve(allBooks);
                const displayList = filtered ? BookService.list({ search: search, category: category }) : fullList;
                const reservations = (refreshCatalog || !vm.summary) && vm.user?.role === 'member' ? loadReadyBooks() : undefined;

                vm.loading = true;
                vm.error = '';

                return $q.all([fullList, displayList, reservations]).then(function ([completeList, visibleList]) {
                    if (version !== requestVersion) {
                        return;
                    }

                    allBooks = completeList;
                    vm.books = pdfOnly ? visibleList.filter((book) => book.digital) : visibleList;
                    vm.summary = {
                        total: allBooks.length,
                        available: allBooks.reduce((total, book) => total + book.available_copies, 0),
                        borrowed: allBooks.reduce((total, book) => total + book.loan_count, 0)
                    };

                    const categoryNames = [...allBooks.map((book) => book.category), category];
                    const uniqueCategories = new Map();
                    categoryNames.filter(Boolean).forEach(function (name) {
                        uniqueCategories.set(name.toLocaleLowerCase(), name);
                    });
                    vm.categories = Array.from(uniqueCategories.values()).sort((a, b) => a.localeCompare(b));
                }).catch(function (response) {
                    if (version === requestVersion) {
                        vm.error = Api.errorMessage(response, 'Could not load the catalog.');
                    }
                }).finally(function () {
                    if (version === requestVersion) {
                        vm.loading = false;
                    }
                });
            };

            vm.clearFilters = function (filterForm) {
                filterForm.search.$rollbackViewValue();
                vm.filters = { search: '', category: null, format: '' };
                vm.load();
            };

            vm.copyStatus = function (book) {
                if (book.digital && !book.total_copies) {
                    return 'Online';
                }
                if (book.available_copies > 0) {
                    return 'Available';
                }
                return book.loan_count < book.total_copies ? 'Reserved' : 'Checked out';
            };

            vm.canBorrow = (book) => book.available_copies > 0 || readyBooks.has(book.id);

            vm.loadMembers = function () {
                const dialog = vm.dialog;
                dialog.loadingMembers = true;
                dialog.memberError = '';
                UserService.members().then(function (members) {
                    dialog.members = members;
                }).catch(function (response) {
                    dialog.memberError = Api.errorMessage(response, 'Could not load library members.');
                }).finally(function () {
                    dialog.loadingMembers = false;
                    if (vm.dialog === dialog) {
                        $timeout(() => $document[0].getElementById('checkout-member')?.focus(), 0, false);
                    }
                });
            };

            vm.openDialog = function (action, book) {
                vm.notice = '';
                vm.dialog = { action: action, book: book, details: actions[action], memberId: null };
                if (action === 'checkout') {
                    vm.loadMembers();
                }
            };

            vm.closeDialog = function () {
                if (vm.dialog && !vm.dialog.pending) {
                    vm.dialog = null;
                }
            };

            function runAction(dialog) {
                const bookId = dialog.book.id;
                if (dialog.action === 'checkout') {
                    const loan = { book_id: bookId, member_id: dialog.memberId };
                    if (dialog.dueDate) {
                        loan.due_date = date(dialog.dueDate, 'yyyy-MM-dd');
                    }
                    return CirculationService.checkout(loan);
                }
                if (dialog.action === 'borrow') {
                    return CirculationService.selfBorrow(bookId);
                }
                return dialog.action === 'reserve' ? CirculationService.reserve(bookId) : BookService.remove(bookId);
            }

            vm.confirmAction = function (form) {
                const dialog = vm.dialog;
                if (!dialog || dialog.pending || form.$invalid || (dialog.action === 'checkout' && !dialog.memberId)) {
                    return;
                }

                dialog.pending = true;
                dialog.error = '';
                runAction(dialog).then(function () {
                    vm.notice = dialog.details.notice;
                    vm.dialog = null;
                    $timeout(() => $document[0].getElementById('catalog-notice')?.focus(), 0, false);
                    vm.load(true);
                }).catch(function (response) {
                    dialog.error = Api.errorMessage(response, 'Could not complete this action.');
                    dialog.pending = false;
                });
            };

            vm.load(true);
        }
    ]);

    app.controller('BookFormController', [
        '$location', '$routeParams', 'BookService', 'Api', 'Notice',
        function ($location, $routeParams, BookService, Api, Notice) {
            const vm = this;
            const bookId = $routeParams.id;

            vm.isEditing = Boolean(bookId);
            vm.currentYear = new Date().getFullYear();
            vm.book = { title: '', author: '', category: '', published_year: null, total_copies: 1 };

            vm.load = function () {
                vm.loading = true;
                vm.loadError = '';
                BookService.get(bookId).then(function (book) {
                    vm.book = {
                        title: book.title,
                        author: book.author,
                        category: book.category || '',
                        published_year: book.published_year,
                        total_copies: book.total_copies
                    };
                    vm.originalTitle = book.title;
                }).catch(function (response) {
                    vm.loadError = Api.errorMessage(response, 'Could not load this book.');
                }).finally(function () {
                    vm.loading = false;
                });
            };

            vm.save = function (form) {
                if (form.$invalid || vm.saving) {
                    return;
                }

                vm.saving = true;
                vm.error = '';
                const saveRequest = vm.isEditing ? BookService.update(bookId, vm.book) : BookService.create(vm.book);

                saveRequest.then(function () {
                    Notice.set('catalog', vm.isEditing ? 'Book details updated.' : 'Book added to the catalog.');
                    $location.path('/books');
                }).catch(function (response) {
                    vm.error = Api.errorMessage(response, 'Could not save the book.');
                }).finally(function () {
                    vm.saving = false;
                });
            };

            if (vm.isEditing) {
                vm.load();
            }
        }
    ]);
}());
