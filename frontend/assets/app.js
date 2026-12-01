(function () {
    'use strict';

    const app = angular.module('libraryApp', ['ngRoute']);
    const staff = ['admin', 'librarian'];
    const members = ['member'];
    const signedIn = [...staff, ...members];
    const admins = ['admin'];

    function loadSession(roles) {
        return ['SessionService', '$location', '$q', function (SessionService, $location, $q) {
            return SessionService.refresh().then(function (user) {
                if (!roles) {
                    return user;
                }
                if (!user) {
                    SessionService.rememberDestination($location.path());
                    $location.path('/login').search({}).replace();
                } else if (roles.includes(user.role)) {
                    return user;
                } else {
                    $location.path('/books').search({}).replace();
                }
                return $q.reject({ redirecting: true });
            });
        }];
    }

    function view(template, controller, alias, roles) {
        return {
            templateUrl: '/assets/templates/' + template + '.html',
            controller: controller,
            controllerAs: alias,
            resolve: { currentUser: loadSession(roles) }
        };
    }

    app.config(['$routeProvider', function ($routeProvider) {
        $routeProvider
            .when('/books', view('catalog', 'CatalogController', 'catalog'))
            .when('/books/new', view('book-form', 'BookFormController', 'editor', staff))
            .when('/books/:id/edit', view('book-form', 'BookFormController', 'editor', staff))
            .when('/books/:id', view('book-preview', 'BookPreviewController', 'reader'))
            .when('/login', view('login', 'LoginController', 'login'))
            .when('/join', view('join', 'JoinController', 'join'))
            .when('/account', view('account', 'AccountController', 'account', signedIn))
            .when('/loans', view('loans', 'LoansController', 'loans', members))
            .when('/circulation', view('loans', 'LoansController', 'loans', staff))
            .when('/reservations', view('reservations', 'ReservationsController', 'reservations', signedIn))
            .when('/users', view('users', 'UsersController', 'users', admins))
            .when('/users/new', view('user-form', 'UserFormController', 'editor', admins))
            .when('/users/:id/edit', view('user-form', 'UserFormController', 'editor', admins))
            .otherwise({ redirectTo: '/books' });
    }]);

    app.controller('ShellController', [
        '$scope', '$location', '$route', 'SessionService', 'Api',
        function ($scope, $location, $route, SessionService, Api) {
            const vm = this;
            vm.session = SessionService.state;
            vm.isCurrent = (path) => $location.path() === path || $location.path().startsWith(path + '/');
            vm.isStaff = () => SessionService.isStaff(vm.session.user);

            $scope.$on('$routeChangeStart', () => { vm.routeError = ''; });
            $scope.$on('$routeChangeError', function (_event, _next, _previous, response) {
                if (!response?.redirecting) {
                    vm.routeError = Api.errorMessage(response, 'Could not open this page.');
                }
            });
            vm.retry = () => $route.reload();

            vm.signOut = function () {
                if (vm.signingOut) {
                    return;
                }
                vm.signingOut = true;
                vm.alert = '';
                SessionService.signOut().then(function () {
                    SessionService.takeDestination();
                    if ($location.path() === '/books') {
                        $route.reload();
                    } else {
                        $location.path('/books').search({});
                    }
                }).catch(function (response) {
                    vm.alert = Api.errorMessage(response, 'Could not sign out. Please try again.');
                }).finally(function () {
                    vm.signingOut = false;
                });
            };
        }
    ]);
}());
