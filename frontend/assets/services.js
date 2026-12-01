(function () {
    'use strict';

    const app = angular.module('libraryApp');

    function item(endpoint, id) {
        return endpoint + '/' + encodeURIComponent(id);
    }

    app.factory('Transport', ['$http', function ($http) {
        return function (method, url, options = {}) {
            return $http({
                method: method,
                url: url,
                params: options.params,
                data: options.data,
                headers: options.token ? { 'X-CSRF-Token': options.token } : undefined
            }).then((response) => response.data);
        };
    }]);

    app.factory('SessionService', ['$q', 'Transport', function ($q, Transport) {
        const state = { ready: false, user: null };
        let csrfToken;
        let pending;
        let destination;

        function applySession(payload) {
            state.user = payload.user;
            csrfToken = payload.csrf_token;
            state.ready = true;
            return state.user;
        }

        function refresh() {
            if (!pending) {
                pending = Transport('GET', '/api/session').then(applySession).finally(function () {
                    pending = null;
                });
            }
            return pending;
        }

        function token() {
            if (pending) {
                return pending.then(() => csrfToken);
            }
            return csrfToken ? $q.resolve(csrfToken) : refresh().then(() => csrfToken);
        }

        function authenticate(operation, data) {
            return token().then((csrf) => Transport('POST', '/api/auth/' + operation, {
                data: data,
                token: csrf
            })).then(function (payload) {
                applySession(payload);
                return payload;
            }).catch(function (response) {
                if (response.status !== 403) {
                    return $q.reject(response);
                }
                return refresh().finally(() => $q.reject(response));
            });
        }

        return {
            state: state,
            refresh: refresh,
            token: token,
            signIn: (credentials) => authenticate('login', credentials),
            register: (profile) => authenticate('register', profile),
            signOut: () => authenticate('logout'),
            changePassword: (passwords) => authenticate('password', passwords),
            isStaff: (user) => user?.role === 'admin' || user?.role === 'librarian',
            rememberDestination: (path) => { destination = path; },
            takeDestination: () => {
                const path = destination;
                destination = null;
                return path;
            }
        };
    }]);

    app.factory('Api', ['$q', '$location', 'Transport', 'SessionService', function ($q, $location, Transport, SessionService) {
        function refreshAfterAuthError(response) {
            if (response.status !== 401 && response.status !== 403) {
                return $q.reject(response);
            }

            return SessionService.refresh().then(function (user) {
                if (!user && response.status === 401) {
                    SessionService.rememberDestination($location.path());
                    $location.path('/login').search({});
                }
                return $q.reject(response);
            }, () => $q.reject(response));
        }

        return {
            get: (url, params) => Transport('GET', url, { params: params }).catch(refreshAfterAuthError),
            write: (method, url, data) => SessionService.token()
                .then((token) => Transport(method, url, { data: data, token: token }))
                .catch(refreshAfterAuthError),
            errorMessage: (response, fallback) => {
                const message = response?.data?.error;
                return typeof message === 'string' && message ? message : fallback;
            }
        };
    }]);

    app.factory('BookService', ['Api', function (Api) {
        const endpoint = '/api/books';
        return {
            list: (filters) => Api.get(endpoint, filters),
            get: (id) => Api.get(item(endpoint, id)),
            create: (book) => Api.write('POST', endpoint, book),
            update: (id, book) => Api.write('PUT', item(endpoint, id), book),
            remove: (id) => Api.write('DELETE', item(endpoint, id))
        };
    }]);

    app.factory('CirculationService', ['Api', function (Api) {
        const loans = '/api/loans';
        const holds = '/api/holds';
        return {
            loans: () => Api.get(loans),
            checkout: (loan) => Api.write('POST', loans, loan),
            selfBorrow: (bookId) => Api.write('POST', item('/api/books', bookId) + '/self-borrow'),
            returnLoan: (id) => Api.write('POST', item(loans, id) + '/return'),
            reservations: () => Api.get(holds),
            reserve: (bookId) => Api.write('POST', holds, { book_id: bookId }),
            cancel: (id) => Api.write('POST', item(holds, id) + '/cancel')
        };
    }]);

    app.factory('UserService', ['Api', function (Api) {
        const users = '/api/users';
        return {
            list: () => Api.get(users),
            get: (id) => Api.get(item(users, id)),
            members: () => Api.get('/api/members'),
            create: (user) => Api.write('POST', users, user),
            update: (id, user) => Api.write('PUT', item(users, id), user)
        };
    }]);

    app.factory('Notice', [function () {
        const messages = new Map();
        return {
            set: (page, message) => messages.set(page, message),
            take: (page) => {
                const message = messages.get(page);
                messages.delete(page);
                return message;
            }
        };
    }]);

    app.constant('roleLabels', { admin: 'Admin', librarian: 'Librarian', member: 'Member' });
    app.constant('phonePattern', /^(?=(?:\D*[0-9]){7,15}\D*$)\+?[0-9 ().-]+$/);
}());
