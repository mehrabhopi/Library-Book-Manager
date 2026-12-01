(function () {
    'use strict';

    const app = angular.module('libraryApp', ['ngRoute']);

    app.config(['$routeProvider', function ($routeProvider) {
        $routeProvider
            .when('/books', {
                templateUrl: '/assets/templates/catalog.html',
                controller: 'CatalogController',
                controllerAs: 'catalog'
            })
            .when('/books/new', {
                templateUrl: '/assets/templates/book-form.html',
                controller: 'BookFormController',
                controllerAs: 'editor'
            })
            .when('/books/:id/edit', {
                templateUrl: '/assets/templates/book-form.html',
                controller: 'BookFormController',
                controllerAs: 'editor'
            })
            .otherwise({ redirectTo: '/books' });
    }]);

    app.factory('BookService', ['$http', function ($http) {
        const endpoint = '/api/books';
        const dataFrom = (response) => response.data;
        const bookUrl = (id) => endpoint + '/' + encodeURIComponent(id);

        return {
            list: (filters) => $http.get(endpoint, { params: filters }).then(dataFrom),
            get: (id) => $http.get(bookUrl(id)).then(dataFrom),
            create: (book) => $http.post(endpoint, book).then(dataFrom),
            update: (id, book) => $http.put(bookUrl(id), book).then(dataFrom),
            remove: (id) => $http.delete(bookUrl(id)),
            borrow: (id, borrowerName) => $http.post(bookUrl(id) + '/borrow', {
                borrower_name: borrowerName
            }).then(dataFrom),
            returnBook: (id) => $http.post(bookUrl(id) + '/return').then(dataFrom),
            errorMessage: (response, fallback) => {
                const message = response.data && response.data.error;
                return typeof message === 'string' && message ? message : fallback;
            }
        };
    }]);

    app.factory('CatalogNotice', [function () {
        let message = '';

        return {
            set: (newMessage) => { message = newMessage; },
            take: () => {
                const pendingMessage = message;
                message = '';
                return pendingMessage;
            }
        };
    }]);

    const bookActions = {
        borrow: {
            label: 'Borrow book',
            instruction: 'Enter the name of the person borrowing this book.',
            notice: 'Book marked as borrowed.',
            execute: (books, action) => books.borrow(action.book.id, action.borrowerName)
        },
        returnBook: {
            label: 'Return book',
            instruction: 'Confirm that this book has been returned to the library.',
            notice: 'Book marked as returned.',
            execute: (books, action) => books.returnBook(action.book.id)
        },
        remove: {
            label: 'Delete book',
            instruction: 'This permanently removes the book from the catalog.',
            notice: 'Book deleted from the catalog.',
            execute: (books, action) => books.remove(action.book.id)
        }
    };

    app.controller('CatalogController', [
        '$q', '$timeout', '$document', 'BookService', 'CatalogNotice',
        function ($q, $timeout, $document, BookService, CatalogNotice) {
            const vm = this;
            let allBooks = [];
            let requestVersion = 0;

            vm.books = [];
            vm.filters = { search: '', category: null };
            vm.sort = 'title';
            vm.notice = CatalogNotice.take();

            vm.load = function (refreshCatalog) {
                const version = ++requestVersion;
                const search = (vm.filters.search || '').trim();
                const category = vm.filters.category || '';
                const needsFullList = refreshCatalog || !vm.summary;
                let fullListRequest = needsFullList ? BookService.list() : $q.when(allBooks);
                let displayRequest = fullListRequest;

                vm.loading = true;
                vm.error = '';

                if (search || category) {
                    displayRequest = BookService.list({ search: search, category: category });
                } else if (!needsFullList) {
                    fullListRequest = displayRequest = BookService.list();
                }

                return $q.all([fullListRequest, displayRequest]).then(function ([completeList, visibleList]) {
                    if (version !== requestVersion) {
                        return;
                    }

                    allBooks = completeList;
                    vm.books = visibleList;
                    const borrowedCount = allBooks.filter((book) => book.is_borrowed).length;
                    vm.summary = {
                        total: allBooks.length,
                        available: allBooks.length - borrowedCount,
                        borrowed: borrowedCount
                    };

                    const categoryNames = [...allBooks.map((book) => book.category), category];
                    const uniqueCategories = new Map();
                    categoryNames.filter(Boolean).forEach(function (name) {
                        uniqueCategories.set(name.toLocaleLowerCase(), name);
                    });
                    vm.categories = Array.from(uniqueCategories.values()).sort((a, b) => a.localeCompare(b));
                }).catch(function (response) {
                    if (version === requestVersion) {
                        vm.error = BookService.errorMessage(response, 'Could not load the catalog.');
                    }
                }).finally(function () {
                    if (version === requestVersion) {
                        vm.loading = false;
                    }
                });
            };

            vm.clearFilters = function (filterForm) {
                filterForm.search.$rollbackViewValue();
                vm.filters = { search: '', category: null };
                vm.load();
            };

            vm.openDialog = function (action, book) {
                vm.notice = '';
                vm.dialog = { action: action, book: book, details: bookActions[action], borrowerName: '' };
            };

            vm.closeDialog = function () {
                if (vm.dialog && !vm.dialog.pending) {
                    vm.dialog = null;
                }
            };

            vm.confirmAction = function (form) {
                const dialog = vm.dialog;
                if (!dialog || dialog.pending || form.$invalid) {
                    return;
                }

                dialog.pending = true;
                dialog.error = '';
                dialog.details.execute(BookService, dialog).then(function () {
                    vm.notice = dialog.details.notice;
                    vm.dialog = null;
                    $timeout(function () {
                        $document[0].getElementById('catalog-notice')?.focus();
                    }, 0, false);
                    vm.load(true);
                }).catch(function (response) {
                    dialog.error = BookService.errorMessage(response, 'Could not update this book.');
                    dialog.pending = false;
                });
            };

            vm.load(true);
        }
    ]);

    app.controller('BookFormController', [
        '$location', '$routeParams', 'BookService', 'CatalogNotice',
        function ($location, $routeParams, BookService, CatalogNotice) {
            const vm = this;
            const bookId = $routeParams.id;

            vm.isEditing = Boolean(bookId);
            vm.currentYear = new Date().getFullYear();
            vm.book = { title: '', author: '', category: '', published_year: null };

            vm.load = function () {
                vm.loading = true;
                vm.loadError = '';
                BookService.get(bookId).then(function (book) {
                    vm.book = {
                        title: book.title,
                        author: book.author,
                        category: book.category || '',
                        published_year: book.published_year
                    };
                    vm.originalTitle = book.title;
                }).catch(function (response) {
                    vm.loadError = BookService.errorMessage(response, 'Could not load this book.');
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
                    CatalogNotice.set(vm.isEditing ? 'Book details updated.' : 'Book added to the catalog.');
                    $location.path('/books');
                }).catch(function (response) {
                    vm.error = BookService.errorMessage(response, 'Could not save the book.');
                }).finally(function () {
                    vm.saving = false;
                });
            };

            if (vm.isEditing) {
                vm.load();
            }
        }
    ]);

    app.directive('catalogDialog', ['$timeout', function ($timeout) {
        return {
            link: function (scope, element, attributes) {
                const dialog = element[0];
                const document = dialog.ownerDocument;
                let trigger;

                function handleCancel(event) {
                    event.preventDefault();
                    scope.$evalAsync(attributes.onDialogCancel);
                }

                dialog.addEventListener('cancel', handleCancel);
                scope.$watch(attributes.catalogDialog, function (state) {
                    if (state && !dialog.open) {
                        trigger = document.activeElement;
                        dialog.showModal();
                        $timeout(function () {
                            dialog.querySelector('[data-dialog-focus]')?.focus();
                        }, 0, false);
                    } else if (!state && dialog.open) {
                        dialog.close();
                        if (trigger && trigger.isConnected) {
                            trigger.focus();
                        }
                    }
                });

                scope.$on('$destroy', function () {
                    dialog.removeEventListener('cancel', handleCancel);
                    if (dialog.open) {
                        dialog.close();
                    }
                });
            }
        };
    }]);

    app.directive('focusTarget', [function () {
        return {
            link: function (scope, element, attributes) {
                function focus(event) {
                    event.preventDefault();
                    element[0].ownerDocument.getElementById(attributes.focusTarget)?.focus();
                }

                element.on('click', focus);
                scope.$on('$destroy', () => element.off('click', focus));
            }
        };
    }]);

    app.directive('focusRenderedView', ['$timeout', function ($timeout) {
        return {
            link: function (scope, element) {
                let rendered = false;

                scope.$on('$viewContentLoaded', function () {
                    if (rendered) {
                        $timeout(() => element[0].focus(), 0, false);
                    }
                    rendered = true;
                });
            }
        };
    }]);
}());
